"""Batch-aware single-token replay for frozen Gemma4 E4B on a dedicated CUDA stream."""
import contextlib
import functools

import torch
from transformers.cache_utils import DynamicCache, DynamicLayer, DynamicSlidingWindowLayer
from transformers.integrations.sdpa_attention import sdpa_attention_forward
from transformers.models.gemma4.modeling_gemma4 import (
    Gemma4CausalLMOutputWithPast, apply_rotary_pos_emb,
    create_causal_mask, create_sliding_window_causal_mask,
)


class Windows:
    """A complete 511-position history per non-shared sliding layer."""
    def __init__(self, cache):
        self.pairs = {
            i: (torch.empty_like(layer.keys), torch.empty_like(layer.values))
            for i, layer in enumerate(cache.layers) if type(layer) is DynamicSlidingWindowLayer
        }

    def update(self, k, v, index):
        a, b = self.pairs[index]
        key = torch.cat((a, k), dim=-2)
        value = torch.cat((b, v), dim=-2)
        a.copy_(key[:, :, 1:])
        b.copy_(value[:, :, 1:])
        return key, value


class Plan:
    """Capture once per batch and sliding-mask layout. Replay segments in capture order."""
    def __init__(self, model, forward, inputs, cache):
        self.pool = torch.cuda.graph_pool_handle()
        self.blocks = []
        self.static = [x.clone() if x is not None else None for x in inputs]
        self.windows = Windows(cache)
        patched = []
        try:
            for layer in model.model.layers:
                attn = layer.self_attn
                if not attn.is_sliding:
                    if 'forward' in attn.__dict__:
                        raise RuntimeError('Already patched attention')
                    attn.forward = self.boundary(attn)
                    patched.append(attn)
            self.begin()
            try:
                x, ple, pos, mask = self.static
                result = forward(inputs_embeds=x, per_layer_inputs=ple, position_ids=pos,
                    attention_mask={'sliding_attention': mask, 'full_attention': None},
                    past_key_values=self.windows, use_cache=True, return_dict=True, logits_to_keep=1)
            finally:
                if torch.cuda.is_current_stream_capturing():
                    self.graph.capture_end()
            self.logits = result.logits
        finally:
            for attn in patched:
                del attn.forward

    def begin(self):
        self.graph = torch.cuda.CUDAGraph()
        self.graph.capture_begin(pool=self.pool)

    def boundary(self, a):
        def split(hidden_states, position_embeddings, **kw):
            shape = (*hidden_states.shape[:-1], -1, a.head_dim)
            c, s = position_embeddings

            def rotate(z):
                return apply_rotary_pos_emb(z, c, s, unsqueeze_dim=2).transpose(1, 2)

            q = rotate(a.q_norm(a.q_proj(hidden_states).view(shape)))
            k = v = None
            if not a.is_kv_shared_layer:
                raw = a.k_proj(hidden_states).view(shape)
                value = a.v_proj(hidden_states).view(shape) if a.v_proj is not None else raw
                k = rotate(a.k_norm(raw))
                v = a.v_norm(value).transpose(1, 2)
            self.graph.capture_end()
            target = torch.empty_like(q.transpose(1, 2), memory_format=torch.contiguous_format)
            self.blocks.append((self.graph, a, q, k, v, target))
            self.begin()
            return a.o_proj(target.reshape(*hidden_states.shape[:-1], -1)), None
        return split

    def bind(self, cache):
        for i, (k, v) in self.windows.pairs.items():
            layer = cache.layers[i]
            k.copy_(layer.keys)
            v.copy_(layer.values)
            layer.keys, layer.values = k, v

    def release(self, cache):
        for i in self.windows.pairs:
            layer = cache.layers[i]
            layer.keys, layer.values = layer.keys.clone(), layer.values.clone()


def append(layer, k, v, slabs):
    """Only the logical length participates in SDPA. Storage belongs to this request."""
    n = layer.keys.size(-2)
    buffers = slabs.get(layer)
    if buffers is None or n == buffers[0].size(-2):
        buffers = []
        for src in (layer.keys, layer.values):
            buf = src.new_empty((*src.shape[:-2], n + 512, src.size(-1)))
            buf[:, :, :n].copy_(src)
            buffers.append(buf)
        slabs[layer] = buffers
    for buf, new in zip(buffers, (k, v)):
        buf[:, :, n:n+1].copy_(new)
    layer.keys, layer.values = (buf[:, :, :n+1] for buf in buffers)
    return layer.keys, layer.values


class Accelerator:
    def __init__(self, model, *, grouped=True, compact=False):
        self.model = model
        self.stream = torch.cuda.current_stream()
        if (self.stream == torch.cuda.default_stream() or not torch.is_inference_mode_enabled()
                or model.training or model.config.sliding_window != 512
                or model.config._attn_implementation != 'sdpa'):
            raise ValueError('Use an eval model with SDPA in inference mode on a dedicated stream')
        self.grouped = grouped
        self.compact = compact
        self.compacted = 0
        self.plans = {}
        self.steps = self.grouped_calls = self.captures = 0
        self.session = None
        self.slabs = {}
        self._active = False

    def release(self):
        if self.session is not None:
            plan, cache = self.session
            self.session = None
            self.slabs.clear()
            plan.release(cache)

    def prefill(self, forward, kw):
        cache = kw['past_key_values']
        update = cache.update

        def compact_update(key, value, layer_idx, *args, **kwargs):
            result = update(key, value, layer_idx, *args, **kwargs)
            layer = cache.layers[layer_idx]
            # The returned full KV still serves this layer's attention. Only the
            # cached tail needs its own storage once the full KV goes out of scope.
            if type(layer) is DynamicSlidingWindowLayer and key.size(-2) >= 512:
                layer.keys = layer.keys.clone(memory_format=torch.contiguous_format)
                layer.values = layer.values.clone(memory_format=torch.contiguous_format)
                self.compacted += 1
            return result

        if not self.compact:
            return forward(**kw)
        if 'update' in cache.__dict__:
            raise RuntimeError('Already patched cache')
        try:
            cache.update = compact_update
            return forward(**kw)
        finally:
            del cache.update

    def attention(self, layer, query, k, v, mask):
        b = query.size(0)
        if (self.grouped and query.shape == (b, 8, 1, 512) and k.shape[:2] == (b, 2)
                and (mask is None or mask.shape == (b, 1, 1, k.size(-2)))):
            # The four heads in each group are queries at the same time position.
            out = torch.nn.functional.scaled_dot_product_attention(
                query.reshape(b, 2, 4, 512), k, v, attn_mask=mask,
                dropout_p=0., is_causal=False, scale=layer.scaling)
            self.grouped_calls += 1
            return out.reshape(b, 1, 8, 512)
        return sdpa_attention_forward(layer, query, k, v, mask,
                                      dropout=0., scaling=layer.scaling)[0]

    def step(self, forward, ids, pos, mask, cache):
        net = self.model.model
        emb = net.embed_tokens(ids)
        ple = net.get_per_layer_inputs(ids, emb)
        args = dict(config=net.config, inputs_embeds=emb, position_ids=pos,
                    attention_mask=mask, past_key_values=cache)
        smask = create_sliding_window_causal_mask(**args)
        fmask = create_causal_mask(**args)
        inputs = (emb, ple, pos, smask)
        signature = tuple(None if x is None else (x.shape, x.dtype, x.device) for x in inputs)
        plan = self.plans.get(signature)
        if plan is None:
            self.release()
            plan = Plan(self.model, forward, inputs, cache)
            self.plans[signature] = plan
            self.captures += 1
        for dst, src in zip(plan.static, inputs):
            if src is not None:
                dst.copy_(src)
        if self.session != (plan, cache):
            self.release()
            plan.bind(cache)
            self.session = (plan, cache)
        shared = {}
        for graph, layer, q, k, v, dst in plan.blocks:
            graph.replay()
            if layer.is_kv_shared_layer:
                k, v = shared[layer.layer_type]
            else:
                k, v = append(cache.layers[layer.layer_idx], k, v, self.slabs)
            if layer.store_full_length_kv:
                shared[layer.layer_type] = (k, v)
            dst.copy_(self.attention(layer, q, k, v, fmask))
        plan.graph.replay()
        for i in plan.windows.pairs:
            cache.layers[i].cumulative_length += 1
        self.steps += 1
        return Gemma4CausalLMOutputWithPast(logits=plan.logits.clone(), past_key_values=cache)

    def eligible(self, args, kw):
        ids, pos, cache = (kw.get(k) for k in ('input_ids', 'position_ids', 'past_key_values'))
        if (args or ids is None or ids.ndim != 2 or ids.size(1) != 1
                or pos is None or pos.shape != ids.shape
                or type(cache) is not DynamicCache or cache.get_seq_length() < 512
                or getattr(cache, 'offloading', False) or self.model.training
                or not torch.is_inference_mode_enabled() or torch.cuda.current_stream() != self.stream
                or not kw.get('return_dict') or not kw.get('use_cache', True)
                or kw.get('logits_to_keep') != 1
                or set(kw) - {'input_ids', 'position_ids', 'past_key_values',
                              'attention_mask', 'use_cache', 'return_dict', 'logits_to_keep'}):
            return False
        n, b = cache.get_seq_length(), ids.size(0)
        mask = kw.get('attention_mask')
        if mask is not None and mask.shape != (b, n+1):
            return False
        if self.session is not None and self.session[1] is cache:
            return True
        return all(type(l) in (DynamicLayer, DynamicSlidingWindowLayer)
                   and l.get_seq_length() == n and l.keys.size(0) == b
                   and l.keys.size(-2) == (511 if l.is_sliding else n)
                   for l in cache.layers)

    @contextlib.contextmanager
    def active(self):
        if self._active:
            raise RuntimeError('Nested active contexts are unsupported')
        model = self.model
        original = model.forward
        previous = model.__dict__.get('forward')

        @functools.wraps(original)
        def run(*args, **kw):
            if not self.eligible(args, kw):
                self.release()
                ids, cache = kw.get('input_ids'), kw.get('past_key_values')
                if (not args and ids is not None and ids.ndim == 2 and ids.size(1) >= 512
                        and type(cache) is DynamicCache and cache.get_seq_length() == 0
                        and not getattr(cache, 'offloading', False)
                        and not model.training and torch.is_inference_mode_enabled()
                        and torch.cuda.current_stream() == self.stream and self.compact):
                    return self.prefill(original, kw)
                return original(*args, **kw)
            return self.step(original, kw['input_ids'], kw['position_ids'],
                             kw.get('attention_mask'), kw['past_key_values'])
        self._active = True
        try:
            model.forward = run
            yield
        finally:
            if previous is None:
                del model.forward
            else:
                model.forward = previous
            self._active = False
            self.release()

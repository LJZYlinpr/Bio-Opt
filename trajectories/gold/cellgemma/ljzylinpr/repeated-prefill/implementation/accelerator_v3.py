"""Optional single-group prefill reuse for the frozen accelerator_v2."""
import contextlib
import copy

import torch
from transformers.cache_utils import DynamicLayer, DynamicSlidingWindowLayer
from transformers.models.gemma4.modeling_gemma4 import Gemma4CausalLMOutputWithPast
from accelerator_v2 import Accelerator as Decoder


class Accelerator(Decoder):
    def __init__(self, model, *, grouped=True, compact=True):
        super().__init__(model, grouped=grouped, compact=compact)
        self.hits = self.misses = 0
        self.snapshot = self.snapshot_key = None
        self._group = False

    @contextlib.contextmanager
    def prefill_group(self):
        """Scope one prompt batch across separate, independently seeded generate calls."""
        if self._group or self._active or not self.compact:
            raise RuntimeError('Use a single group outside active() with compact=True')
        self._group = True
        try:
            yield
        finally:
            self.snapshot = self.snapshot_key = None
            self._group = False

    def prefill(self, forward, kw):
        if not self._group:
            return super().prefill(forward, kw)
        cache = kw['past_key_values']
        key = self.key(kw)
        if (key is None or not kw.get('return_dict') or kw.get('logits_to_keep') != 1
                or not kw.get('use_cache', True)
                or any(type(layer) not in (DynamicLayer, DynamicSlidingWindowLayer)
                       for layer in cache.layers)):
            self.snapshot = self.snapshot_key = None
            return super().prefill(forward, kw)
        if self.snapshot is not None and self.snapshot_key == key:
            # Layers have independent metadata. The read-only storage is never
            # updated in place. bind() copies windows, append() writes fresh slabs.
            logits, layers = self.snapshot
            cache.layers = [copy.copy(layer) for layer in layers]
            self.hits += 1
            return Gemma4CausalLMOutputWithPast(logits=logits.clone(), past_key_values=cache)
        self.snapshot = self.snapshot_key = None
        result = super().prefill(forward, kw)
        if (type(result) is Gemma4CausalLMOutputWithPast
                and set(result.keys()) == {'logits', 'past_key_values'}
                and result.past_key_values is cache and result.logits.size(1) == 1):
            self.snapshot = (result.logits.clone(), [copy.copy(layer) for layer in cache.layers])
            self.snapshot_key = key
            self.misses += 1
        return result

    @staticmethod
    def key(kw):
        if set(kw) - {'input_ids', 'position_ids', 'past_key_values',
                      'attention_mask', 'use_cache', 'return_dict', 'logits_to_keep'}:
            return None
        fields = []
        for name, value in sorted(kw.items()):
            if name == 'past_key_values':
                continue
            if type(value) is torch.Tensor:
                data = value.contiguous().view(torch.uint8).cpu().numpy().tobytes()
                fields.append((name, value.dtype, value.device, value.shape, value.stride(), data))
            elif value is None or type(value) in (int, bool, float, str):
                fields.append((name, type(value), value))
            else:
                return None
        return tuple(fields)

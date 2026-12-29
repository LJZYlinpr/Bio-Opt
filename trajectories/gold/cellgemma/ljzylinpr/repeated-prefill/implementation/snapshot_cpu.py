"""CPU test of compact prefill and snapshot fork, without CUDA replay."""
import copy, hashlib, weakref, gc
import torch
from transformers import AutoConfig, AutoModelForCausalLM
from transformers.cache_utils import DynamicCache
from accelerator_v3 import Accelerator

torch.set_num_threads(3)
torch.set_num_interop_threads(1)

def digest(t):
    return hashlib.sha256(t.contiguous().view(torch.uint8).numpy().tobytes()).hexdigest()

def check(a,b):
    assert digest(a.logits) == digest(b.logits)
    for x,y in zip(a.past_key_values.layers,b.past_key_values.layers):
        assert x.get_seq_length()==y.get_seq_length()
        assert (digest(x.keys),digest(x.values))==(digest(y.keys),digest(y.values))

with torch.inference_mode():
    torch.manual_seed(102)
    c=AutoConfig.from_pretrained('../model')
    c.vocab_size=c.vocab_size_per_layer_input=128
    c.num_hidden_layers=4;c.num_kv_shared_layers=2
    c.layer_types=['sliding_attention','full_attention']*2
    c.intermediate_size=64;c.hidden_size=32;c.hidden_size_per_layer_input=16
    c.num_attention_heads=4;c.num_key_value_heads=2
    c.head_dim=16;c.global_head_dim=16
    c._attn_implementation='sdpa'
    m=AutoModelForCausalLM.from_config(c,dtype=torch.bfloat16).eval()
    g=object.__new__(Accelerator)
    g._active=g._group=False
    g.snapshot=g.snapshot_key=None
    g.compact=True;g.hits=g.misses=g.compacted=0
    for b,n in [(13,530),(12,512)]:
        ids=torch.randint(3,127,(b,n))
        mask=(torch.arange(n)[None,:]>=torch.arange(b)[:,None]*3).long()
        ids*=mask
        pos=mask.cumsum(-1)-1
        pos.masked_fill_(mask==0,0)
        def prefill(fast):
            kw=dict(input_ids=ids,attention_mask=mask,position_ids=pos,
                use_cache=True,return_dict=True,logits_to_keep=1,past_key_values=DynamicCache(config=c))
            return g.prefill(m.forward,kw) if fast else m(**kw)
        ref=prefill(False)
        with g.prefill_group():
            prev=None
            for j in range(10):
                test=prefill(True)
                check(ref,test)
                layer=test.past_key_values.layers[0]
                assert layer.keys.untyped_storage().nbytes()==layer.keys.numel()*layer.keys.element_size()
                assert layer.keys.data_ptr()==g.snapshot[1][0].keys.data_ptr()
                assert layer is not g.snapshot[1][0]
                if prev is not None:
                    assert prev is not layer
                prev=layer
                next_ids=torch.randint(3,127,(b,1))
                next_mask=torch.cat([mask,torch.ones(b,1,dtype=mask.dtype)],dim=-1)
                next_pos=pos[:,-1:]+1
                kw=dict(input_ids=next_ids,attention_mask=next_mask,position_ids=next_pos,
                    use_cache=True,return_dict=True,logits_to_keep=1)
                original=prefill(False)
                check(m(**kw,past_key_values=original.past_key_values),
                      m(**kw,past_key_values=test.past_key_values))
                assert g.snapshot[1][0].get_seq_length()==n
                assert digest(g.snapshot[1][0].keys)==digest(ref.past_key_values.layers[0].keys)
                del test,original
            assert g.hits==9*g.misses
            print(b,n,'10 requests, 9 hits, compact tail, KV and logits PASS')
            ids[0,-1]=int(ids[0,-1])%100+3
            assert not torch.equal(ids, torch.tensor(list(g.snapshot_key[1][-1]),dtype=torch.uint8))
            before=g.misses
            check(prefill(False),prefill(True))
            assert g.misses==before+1
            print('changed token invalidated snapshot PASS')
            g.hits=g.misses=0
        assert g.snapshot is None and g.snapshot_key is None and not g._group
    try:
        with g.prefill_group():
            prefill(True)
            raise ValueError('injection')
    except ValueError:
        pass
    assert g.snapshot is None and not g._group
    print('exception cleanup PASS')

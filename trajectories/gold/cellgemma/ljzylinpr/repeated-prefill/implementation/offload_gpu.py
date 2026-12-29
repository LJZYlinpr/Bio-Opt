import torch, transformers
from transformers import AutoConfig, AutoModelForCausalLM
from accelerator_v4 import Accelerator
import argparse,contextlib
p=argparse.ArgumentParser()
p.add_argument('--groups', action='store_true')
p.add_argument('--compact', action='store_true')
opts=p.parse_args()
torch.set_num_threads(3)
torch.set_num_interop_threads(1)
torch.cuda.set_per_process_memory_fraction(1.5*2**30/torch.cuda.mem_get_info()[1])
class HostPLE(torch.nn.Module):
    def __init__(self, embedding):
        super().__init__();self.embedding=embedding
    def forward(self, ids):
        return self.embedding(ids.cpu()).to(ids.device)

with torch.inference_mode(), torch.cuda.stream(torch.cuda.Stream()):
    torch.manual_seed(1000)
    c=AutoConfig.from_pretrained('../model')
    c.vocab_size=c.vocab_size_per_layer_input=1024
    c.num_hidden_layers=12;c.num_kv_shared_layers=6;c.layer_types=c.layer_types[:12]
    c.intermediate_size=512;c.hidden_size=256;c.hidden_size_per_layer_input=64
    c._attn_implementation='sdpa'
    m=AutoModelForCausalLM.from_config(c,dtype=torch.bfloat16).requires_grad_(False)
    table=m.model.embed_tokens_per_layer
    m.model.embed_tokens_per_layer=None
    m.cuda().eval()
    m.model.embed_tokens_per_layer=HostPLE(table)
    print(torch.__version__,transformers.__version__,torch.cuda.get_device_name())
    print('heads',[(a.self_attn.head_dim,a.self_attn.num_key_value_groups) for a in m.model.layers])
    g=Accelerator(m,**({'compact': True} if opts.compact else {}))
    def call(x,mask,seed,accel):
        torch.manual_seed(seed)
        before=g.steps
        grouped=g.grouped_calls
        with g.active() if accel else contextlib.nullcontext():
            a=m.generate(x,attention_mask=mask,max_new_tokens=6,do_sample=True,temperature=.7,
                return_dict_in_generate=True,output_logits=True,pad_token_id=0,eos_token_id=1)
        assert g.grouped_calls-grouped == 2*(g.steps-before)
        assert g.session is None and not g.slabs
        return a,torch.cuda.get_rng_state(),g.steps-before
    def check(ref,got):
        assert torch.equal(ref[0].sequences,got[0].sequences)
        assert torch.equal(ref[1],got[1])
        for i,(x,y) in enumerate(zip(ref[0].logits,got[0].logits)):
            assert torch.equal(x.view(torch.uint8),y.view(torch.uint8)),(i,(x-y).abs().max().item())
        for i,(u,v) in enumerate(zip(ref[0].past_key_values.layers,got[0].past_key_values.layers)):
            assert u.get_seq_length()==v.get_seq_length()
            for key in ['keys','values']:
                assert torch.equal(getattr(u,key).contiguous().view(torch.uint8),getattr(v,key).contiguous().view(torch.uint8)),(i,key)
    for n,b,amount in [(512,13,6),(606,12,1),(549,13,2)]:
        ids=torch.randint(3,1000,(b,n),device='cuda')
        mask=(torch.arange(n,device='cuda')[None,:]>=torch.arange(b,device='cuda')[:,None]*amount).long()
        ids*=mask
        with g.prefill_group() if opts.groups else contextlib.nullcontext():
            before=g.offloads
            for j in range(3 if opts.groups else 1):
                a=call(ids,mask,n+j,False)
                z=call(ids,mask,n+j,True)
                check(a,z)
                assert z[2]==max(0,6-max(1,513-n))
                print(n,b,amount,j,'steps',z[2],'captures',g.captures,'tokens logits KV RNG PASS',
                      'hits',getattr(g,'hits',0),'peak MiB',torch.cuda.max_memory_allocated()//2**20)
                assert g.offloads==before+1
                assert g.hits==g.misses*2-2+j
                assert all(p.device.type=='cuda' for p in m.model.layers.parameters())
                del a,z
        assert g.snapshot is None and not g._group
        torch.cuda.empty_cache()
    try:
        with g.active():raise ValueError('injected')
    except ValueError:pass
    assert 'forward' not in m.__dict__
    assert all('forward' not in layer.self_attn.__dict__ for layer in m.model.layers)
    print('restore PASS', 'grouped_calls',g.grouped_calls,'compacted',g.compacted)
    print('offloads',g.offloads,'total prefill with offload',g.offload_seconds,'peak',torch.cuda.max_memory_allocated())

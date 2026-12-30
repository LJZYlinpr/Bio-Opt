"""Exact comparison required per pinned version. Never cache a plan across separate layers."""
import ctypes,torch
from pathlib import Path
lib=ctypes.CDLL(str(Path(__file__).with_name('routed.so')))
f=lib.route
f.restype=ctypes.c_int
f.argtypes=[ctypes.c_void_p]*4+[ctypes.c_int]*5+[ctypes.c_void_p]
def offsets(idx,n):
    col=idx[:,0].contiguous()
    assert idx.dtype==torch.int64 and torch.equal(col[:,None].expand_as(idx),idx)
    assert torch.all(col[1:]>=col[:-1]) and col[0]>=0 and col[-1]<n
    ans=torch.searchsorted(col,torch.arange(n+1,device=idx.device))
    assert int((ans[1:]-ans[:-1]).max())<=3
    return ans
def backward(g,perm,off,mode):
    n,p=perm.shape
    assert g.shape[1]==p and g.dtype==torch.float32 and perm.dtype==off.dtype==torch.int64
    assert perm.device==g.device==off.device==torch.device('cuda',torch.cuda.current_device())
    assert n*p<2**30 and g.numel()<2**30 and mode in (0,1,2)
    g=g.contiguous()
    out=g.new_empty((n,p))
    err=f(out.data_ptr(),g.data_ptr(),perm.data_ptr(),off.data_ptr(),n,p,*perm.stride(),mode,torch.cuda.current_stream().cuda_stream)
    if err:raise RuntimeError(err)
    return out

class Ranked(torch.autograd.Function):
    @staticmethod
    def forward(ctx,u,idx,off,mode):
        values,perm=torch.sort(u,dim=0)
        ctx.save_for_backward(perm,off)
        ctx.mode=mode
        return torch.gather(values.contiguous(),0,idx)
    @staticmethod
    @torch.autograd.function.once_differentiable
    def backward(ctx,g):
        perm,off=ctx.saved_tensors
        return backward(g,perm,off,ctx.mode),None,None,None

import torch,ctypes
from pathlib import Path
from fast import score as standard
lib=ctypes.CDLL(str(Path(__file__).with_name('score.so')))
launch=lib.run
ptr=ctypes.c_void_p
launch.argtypes=[ctypes.c_int]+[ptr]*7+[ctypes.c_int]*2+[ptr]
launch.restype=ctypes.c_int

def calc(i,x,y,d,r=None,h=None,g=None):
    out=torch.empty_like(x)
    err=launch(i,out.data_ptr(),x.data_ptr(),y.data_ptr(),d.data_ptr(),
        r.data_ptr() if r is not None else None,h.data_ptr() if h is not None else None,
        g.data_ptr() if g is not None else None,x.numel(),x.size(1),torch.cuda.current_stream(x.device).cuda_stream)
    if err:raise RuntimeError(err)
    return out

class Score(torch.autograd.Function):
    @staticmethod
    def forward(ctx,x,y):
        raw=torch.linalg.vector_norm(x,2,dim=0,keepdim=True)
        d=raw.clamp_min(1e-8)
        ctx.save_for_backward(x,y,d,raw)
        return calc(0,x,y,d).sum(dim=0).mean()

    @staticmethod
    @torch.autograd.function.once_differentiable
    def backward(ctx,grad):
        x,y,d,raw=ctx.saved_tensors
        g=grad.expand(x.shape[1])/x.shape[1]
        h=calc(1,x,y,d,g=g).T.contiguous().T.sum(dim=0,keepdim=True)
        return calc(2,x,y,d,raw,h,g),None

def score(x,target,y):
    if y is None or not x.is_contiguous() or not x.is_cuda or x.dtype!=torch.float32 or x.numel()>=2**31 or x.ndim!=2:
        return standard(x,target,y)
    assert x.device==torch.device('cuda',torch.cuda.current_device())==y.device
    assert y.shape==x.shape and not y.requires_grad and y.dtype==x.dtype
    return Score.apply(x,y.contiguous())

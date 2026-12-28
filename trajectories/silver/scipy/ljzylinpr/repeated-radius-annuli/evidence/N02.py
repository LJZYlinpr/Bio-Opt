"""Exact multi-radius cKDTree counts or sorted neighbor lists, one reference tree."""
import numpy as np
from scipy.spatial import cKDTree
VARIANTS=('baseline','v1','v2','v3')
SCENARIOS=('small','normal','stress','edge','holdout')

def prepare(scenario,seed):
    rng=np.random.default_rng(seed)
    if scenario=='edge':
        r=np.array([[0.,0.],[0.,0.],[1.,0.],[0.,-1.],[0.,np.nextafter(1.,2.)],[5.,5.]])
        return r,r.copy(),(0.,np.nextafter(1.,0.),1.,np.nextafter(1.,2.)),False
    n,m,radii={'small':(37,24,(.3,)), 'normal':(20000,40000,(.008,.014,.021)),
               'stress':(100000,100000,(.001,.002,.003,.004,.005,.006)),
               'holdout':(71017,123113,(.004,.008,.012,.016))}[scenario]
    r=rng.random((n,2))
    if scenario=='stress':
        r[:n//4]=rng.normal(.5,.07,size=(n//4,2))
    if scenario=='holdout':
        r=rng.beta(1.6,2.9,size=(n,2))
    q=r[rng.integers(0,n,size=m)]
    return r,q,radii,scenario!='small'

def repeated(q):
    # A dispatch hint only. Exact row equality is checked again before reuse.
    sample = np.ascontiguousarray(q[:4096])
    keys = sample.view(np.dtype((np.void,sample.strides[0]))).ravel()
    return len(keys)-len(np.unique(keys)) >= max(4,len(keys)//200)

def balls(tree,q,radii,counts,variant,trace=None):
    fast=(variant!='baseline' and type(q) is np.ndarray and q.ndim==2
          and len(q)>=256 and q.shape[1]==tree.m and q.dtype==np.float64
          and np.isfinite(q).all() and type(radii) is tuple
          and all(np.isscalar(r) and np.isrealobj(r) for r in radii)
          and (variant!='v3' or repeated(q)))
    inv=None
    if fast:
        if trace is not None: trace('BENCH_PATH fast')
        if variant=='v1':
            q,inv=np.unique(q,axis=0,return_inverse=True)
            inv=inv.reshape(-1)
        else:
            order=np.lexsort(q.T[::-1])
            inv=np.empty_like(order)
            q=q[order]
            if variant=='v2':
                inv[order]=np.arange(len(q))
            elif variant=='v3':
                start=np.r_[True,np.any(q[1:]!=q[:-1],axis=1)]
                q=q[start]
                inv[order]=np.cumsum(start)-1
            else:
                raise ValueError(variant)
    else:
        if trace is not None: trace('BENCH_PATH fallback')
    out=[]
    for radius in radii:
        result=tree.query_ball_point(q,r=radius,p=2.,eps=0.,workers=1,
                                     return_sorted=True,return_length=counts)
        if inv is not None:
            if counts:
                result=result[inv]
            else:
                # Downstream callers may mutate individual Python lists.
                restored=np.empty(len(inv),dtype=object)
                for i,j in enumerate(inv):
                    restored[i]=result[j].copy()
                result=restored
        out.append(result)
    return tuple(out)

def run(state,variant):
    ref,q,radii,counts=state
    outputs=balls(cKDTree(ref),q,radii,counts,variant,trace=print)
    if counts:
        return outputs
    return tuple((type(x).__name__,x.dtype.str,x.shape,x.tolist()) for x in outputs)

def validate(state,output):
    ref,q,radii,counts=state
    assert len(output)==len(radii)
    for r,values in zip(radii,output):
        if counts:
            assert values.dtype==np.intp and values.shape==(len(q),)
            assert ((values>=0)&(values<=len(ref))).all()
        else:
            assert values[:3]==('ndarray','|O',(len(q),))
            values=values[3]
            assert all(type(ids) is list and ids==sorted(ids) for ids in values)
        for i in {0,len(q)//2,len(q)-1}:
            a,b=(ref-q[i]).T
            ids=np.flatnonzero(a*a+b*b<=r*r)
            if counts:
                assert values[i]==len(ids)
            else:
                assert values[i]==ids.tolist()

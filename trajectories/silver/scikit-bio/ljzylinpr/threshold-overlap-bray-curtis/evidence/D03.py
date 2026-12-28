"""Use the public pairwise_func hook. Retain skbio validation, IDs and DistanceMatrix."""
import numpy as np
from scipy.sparse import csr_matrix
from scipy.spatial.distance import pdist,squareform
from skbio.diversity import beta_diversity
VARIANTS=('baseline','v1','v2','v3')
SCENARIOS=('small','normal','stress','edge','holdout')

def prepare(scenario,seed):
    rng=np.random.default_rng(seed)
    n,p={'small':(11,17),'normal':(1000,2000),'stress':(1480,3120),
         'edge':(6,9),'holdout':(1277,2641)}[scenario]
    ids=[f'community-{i}' for i in rng.permutation(n)]
    if scenario=='edge':
        x=np.zeros((n,p),dtype=np.int64)
        x[2,0]=2**54+7
        x[3:,2]=[1,2,3]
    else:
        x=rng.binomial(4,.006,size=(n,p)).astype(np.int32)
        if scenario=='holdout':
            x=rng.poisson(rng.uniform(.001,.08,size=p),size=(n,p)).astype(np.int32)
        else:
            x[:,::4]=0
        x[:,1]+=1
        x[0]=0
    return x,ids

def eligible(x):
    return (type(x) is np.ndarray and x.ndim==2 and x.dtype.kind in 'iu'
            and 32<=len(x)<=4096 and 8<=x.shape[1]<=16384 and x.size<=16_000_000
            and x.min()>=0 and int(x.max())<=32 and int(x.sum(dtype=np.int64))<=4_000_000
            and np.count_nonzero(x)<=x.size//5 and np.count_nonzero(~x.any(axis=1))<2)

def occupied(x):
    """Column (j,h) represents h < x[i,j], so inner products sum pairwise minima."""
    a=csr_matrix(x)
    counts=a.data.astype(np.int64)
    totals=np.cumsum(counts)
    width=int(counts.max())
    cols=np.repeat(a.indices.astype(np.int64)*width-totals+counts,counts)
    cols+=np.arange(len(cols))
    indptr=np.r_[0,x.sum(axis=1,dtype=np.int64).cumsum()]
    return csr_matrix((np.ones(len(cols)),cols,indptr),shape=(len(x),x.shape[1]*width))

def pairwise(x,metric,variant,trace=None):
    if metric!='braycurtis' or not eligible(x):
        if trace is not None: trace('BENCH_PATH fallback')
        return pdist(x,metric=metric)
    if trace is not None: trace('BENCH_PATH fast')
    if variant=='v1':
        return pdist(np.ascontiguousarray(x[:,x.any(axis=0)]),metric=metric)
    sums=x.sum(axis=1,dtype=np.float64)
    if variant=='v2':
        overlap=np.zeros((len(x),len(x)),dtype=np.float64)
        for level in range(int(x.max())):
            a=csr_matrix(x>level,dtype=np.float64)
            overlap+=(a@a.T).toarray()
    elif variant=='v3':
        a=occupied(x)
        overlap=(a@a.T).toarray()
    else:
        raise ValueError(variant)
    denom=np.add.outer(sums,sums)
    overlap*=-2.
    overlap+=denom
    np.fill_diagonal(denom,1.)
    overlap/=denom
    return squareform(overlap,checks=False)

def beta(counts,ids,variant='baseline',trace=None):
    if variant=='baseline' or type(counts) is not np.ndarray or counts.ndim!=2 or not counts.size:
        if trace is not None: trace('BENCH_PATH fallback')
        return beta_diversity('braycurtis',counts,ids=ids)
    def callback(x,metric):
        return pairwise(x,metric,variant,trace)
    return beta_diversity('braycurtis',counts,ids=ids,pairwise_func=callback)

def pack(dm):
    return (type(dm).__module__,type(dm).__name__,dm.ids,dm.shape,dm.data)

def run(state,variant):
    return pack(beta(*state,variant=variant,trace=print))

def validate(state,output):
    x,ids=state
    mod,name,index,shape,d=output
    assert name=='DistanceMatrix' and mod.startswith('skbio.') and index==tuple(ids)
    assert d.shape==shape==(len(x),len(x)) and d.dtype==np.float64
    assert (d.diagonal()==0.).all() and np.array_equal(d,d.T,equal_nan=True)
    assert not np.any((d<0)|(d>1))
    for i,j in [(0,1),(1,2),(len(x)//2,len(x)-1)]:
        a,b=x[i].astype(float),x[j].astype(float)
        den=sum(abs(a+b))
        if den:
            assert d[i,j]==sum(abs(a-b))/den
        else:
            assert np.isnan(d[i,j])

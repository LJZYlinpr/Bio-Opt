"""Synthetic sparse communities consumed by unmodified scikit-bio PERMANOVA."""
import numpy as np
from skbio.stats.distance import permanova
import D03 as op
VARIANTS=op.VARIANTS
SCENARIOS=('caller',)

def prepare(scenario,seed):
    assert scenario=='caller'
    rng=np.random.default_rng(seed)
    n,p=1129,3017
    counts=rng.binomial(6,.009,size=(n,p)).astype(np.int32)
    ids=[f'site-{i}' for i in rng.permutation(n)]
    return counts,ids,rng.permutation(n)%5,seed

def run(state,variant):
    counts,ids,group,seed=state
    dm=op.beta(counts,ids,variant,trace=print)
    rng=np.random.default_rng(seed)
    s=permanova(dm,group,permutations=29,seed=rng)
    meta=(s.name,str(s.dtype),s.index.name,str(s.index.dtype),s.index.tolist(),list(s.to_numpy()))
    return op.pack(dm),meta,rng.bit_generator.state

def validate(state,output):
    matrix,meta,after=output
    op.validate(state[:2],matrix)
    method,stat,n,k,f,p,reps=meta[-1]
    assert method=='PERMANOVA' and stat=='pseudo-F' and n==len(state[0]) and k==5
    assert np.isfinite(f) and reps==29 and 1/30<=p<=1
    assert after!=np.random.default_rng(state[-1]).bit_generator.state

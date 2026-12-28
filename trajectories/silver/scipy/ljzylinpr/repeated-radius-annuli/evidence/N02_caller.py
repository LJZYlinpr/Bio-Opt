"""Synthetic multi-scale density summaries with annular count ranks."""
import numpy as np
from scipy.stats import rankdata
import N02 as op
VARIANTS=op.VARIANTS
SCENARIOS=('caller',)

def prepare(scenario,seed):
    assert scenario=='caller'
    rng=np.random.default_rng(seed)
    r=rng.uniform(-1.,1.,size=(47639,2))
    q=r[rng.integers(len(r),size=111587)]
    return r,q,(.009,.016,.026,.038),True

def run(state,variant):
    counts=op.run(state,variant)
    annuli=np.diff(np.stack(counts),axis=0,prepend=0)
    ranks=rankdata(annuli,method='average',axis=1)
    return counts,annuli,ranks

def validate(state,output):
    counts,annuli,ranks=output
    op.validate(state,counts)
    assert np.all(annuli>=0)
    assert np.array_equal(annuli.cumsum(axis=0),np.stack(counts))
    for row,values in zip(annuli,ranks):
        for i in (0,len(row)//2,len(row)-1):
            assert values[i]==np.count_nonzero(row<row[i])+(1+np.count_nonzero(row==row[i]))/2.

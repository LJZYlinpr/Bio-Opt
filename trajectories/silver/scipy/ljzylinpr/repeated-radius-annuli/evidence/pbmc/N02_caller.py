"""Observed UMAP count queries with the center point subtracted in each disk."""
import numpy as np
import N02 as op
from input_source import prepare
from embedding import points
VARIANTS=op.VARIANTS
SCENARIOS=('observed',)
RADII=(.15,.3,.6)

def run(state,variant):
    x,codes,labels,names=points(state)
    counts=op.run((x,x,RADII,True),variant)
    rings=np.column_stack((counts[0]-1,counts[1]-counts[0],counts[2]-counts[1]))
    return dict(coords=x,codes=codes,labels=labels,names=names,counts=counts,annuli=rings)

def validate(state,out):
    x=out['coords']
    op.validate((x,x,RADII,True),out['counts'])
    assert np.all(out['annuli']>=0)
    np.testing.assert_array_equal(np.cumsum(out['annuli'],axis=1)+1,np.column_stack(out['counts']))
    for i in (0,42,2132,len(x)-1):
        d2=np.sum((x-x[i])**2,axis=1)
        for radius,counts in zip(RADII,out['counts']):
            assert counts[i]==np.count_nonzero(d2<=radius**2)

"""Synthetic BED workflow: strand-aware feature counts -> retain scored sites -> coverage."""
import numpy as np
import bioframe as bf
import I01 as op
VARIANTS=op.VARIANTS
SCENARIOS=('caller',)
def prepare(scenario,seed):
    a,b=op.tables(seed,91033,161103,9800000,7300,5,True,True)
    _,c=op.tables(seed+1,6,76009,9800000,1880,5,True,False)
    return (a,b,c)
def run(state,variant):
    a,b,c=state
    q=a.copy()
    counts=op.dispatch(q,b.copy(),variant,{'on':['strand']},True)
    passing=counts.loc[counts['count']>=2].copy()
    before=op.pack(passing)
    covered=bf.coverage(passing,c.copy())
    return dict(counted=op.pack(counts),query_index=op.vector(q.index),passing=before,
                passing_after=op.pack(passing),covered=op.pack(covered))
def validate(state,output):
    a,b,c=state
    obj=output['counted']
    op.validate([(a,b,{'on':['strand']})],[dict(result=obj,index_after=('RangeIndex',None,output['query_index'][1]))])
    ids=np.flatnonzero(obj['values'][-1][1]>=2)
    assert np.array_equal(output['passing']['index'][2][1],ids)
    cov=output['covered']
    assert cov['columns']==list(a)+['count','coverage']
    assert np.array_equal(output['passing_after']['index'][2][1],np.arange(len(ids)))
    assert np.array_equal(cov['values'][4][1],a.row.to_numpy()[ids])
    for ix in range(min(len(ids),7)):
        x=a.iloc[ids[ix]]
        bits=np.zeros(x.end-x.start,dtype=bool)
        for h in c[(c.chrom==x.chrom)&(c.start<x.end)&(c.end>x.start)].itertuples():
            bits[max(h.start-x.start,0):min(h.end,x.end)-x.start]=True
        assert cov['values'][-1][1][ix]==bits.sum()

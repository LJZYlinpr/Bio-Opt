"""Synthetic caller. Scanpy Wilcoxon followed by the public per-group table API."""
import numpy as np
import pandas as pd
from anndata import AnnData
import R02 as op

VARIANTS=op.VARIANTS
SCENARIOS=('caller',)


def prepare(scenario,seed):
    assert scenario=='caller'
    rng=np.random.default_rng(seed)
    n,m,k=3539,1421,7
    group=rng.integers(0,k,n)
    x=rng.negative_binomial(2,.73,(n,m)).astype(np.float32)
    x[:,0]=0
    x[:,1]=2
    obs=pd.DataFrame({'population':pd.Categorical([f'g{j}' for j in group])},
                     index=[f'cell{i}' for i in range(n)])
    return AnnData(np.log1p(x),obs=obs)


def run(state,variant):
    a=state.copy()
    op.rank_genes_groups(a,'population',variant=variant,_trace=print,method='wilcoxon',
                         use_raw=False,tie_correct=True,reference='rest',pts=True)
    frames={}
    for key in a.obs.population.cat.categories:
        table=op.sc.get.rank_genes_groups_df(a,group=key)
        frames[key]=(table.columns.tolist(),table.index.tolist(),table.index.name,
                     str(table.index.dtype),[(str(c.dtype),c.tolist() if c.dtype.kind=='O'
                                              else c.to_numpy()) for _,c in table.items()])
    return op.pack(a.uns['rank_genes_groups']),frames


def validate(state,output):
    markers,frames=output
    op.validate((state,'rest'),markers)
    assert list(frames)==list(markers['names'])
    for key,(cols,idx,name,dtype,arrays) in frames.items():
        assert arrays[cols.index('names')][1]==markers['names'][key]
        np.testing.assert_array_equal(arrays[cols.index('pvals_adj')][1],markers['pvals_adj'][key])

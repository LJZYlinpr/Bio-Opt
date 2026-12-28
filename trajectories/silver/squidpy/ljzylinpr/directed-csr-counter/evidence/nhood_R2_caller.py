"""Synthetic caller for a newly generated five-neighbor graph; never uses stored results."""
import random
import warnings
import numpy as np
import pandas as pd
from scipy.sparse import csr_matrix
from scipy.spatial import cKDTree
from anndata import AnnData
import nhood_R2 as op
VARIANTS=op.VARIANTS
SCENARIOS=('caller',)

def prepare(scenario,seed):
    if scenario!='caller':
        raise ValueError(scenario)
    n,k=15713,17
    rng=np.random.default_rng(seed)
    band=rng.integers(0,5,n)
    x=rng.uniform(-4,4,n)
    y=band*2.0+np.sin(x*1.7)+rng.normal(0,.16,n)
    xy=np.column_stack((x,y))
    j=cKDTree(xy).query(xy,k=6,workers=1)[1][:,1:]
    graph=csr_matrix((np.ones(j.size,'f4'),(np.repeat(np.arange(n),5),j.ravel())),shape=(n,n))
    labels=(band+rng.integers(0,k-2,n))%k
    labels[:k]=np.arange(k)
    cat=pd.Categorical.from_codes(labels,categories=[f'zone-{j:02d}' for j in rng.permutation(k)],ordered=True)
    a=AnnData(obs=pd.DataFrame({'groups':cat},index=pd.Index([f'cell{j}' for j in range(n)],name='id')))
    a.obsp['spatial_connectivities']=graph
    a.uns['annotation']={'assay':'synthetic','permutations':61}
    return a,61,seed

def run(state,variant):
    a,n,seed=state
    b=a.copy()
    rng=(random.getstate(),np.random.get_state())
    with warnings.catch_warnings(record=True) as events:
        warnings.simplefilter('always')
        result=op.nhood_enrichment(b,'groups',n_perms=n,seed=seed,n_jobs=1,copy=False,
                     show_progress_bar=False,variant=variant,trace=op._path)
        saved=b.uns['groups_nhood_enrichment']
        names=b.obs.groups.cat.categories
        z=pd.DataFrame(saved['zscore'],index=names,columns=names)
        counts=pd.DataFrame(saved['count'],index=names,columns=names)
        totals=counts.sum(axis=1)
        top=[]
        for label,values in z.iterrows():
            finite=values[np.isfinite(values)]
            top.append((label,finite.idxmax() if len(finite) else None))
    return dict(returned=result,before=op._snapshot(a),after=op._snapshot(b),uns=dict(b.uns),
                storage=[op._storage(x) for x in saved.values()],warnings=op._warnings(events),
                row_totals=(totals.index.tolist(),totals.to_numpy()),strongest=top,
                rng_before=rng,rng_after=(random.getstate(),np.random.get_state()))

def validate(state,output):
    a,n,seed=state
    assert output['returned'] is None and list(a.uns)==['annotation']
    b=output['uns']['groups_nhood_enrichment']
    check=dict(result=(b['zscore'],b['count']),before=output['before'],after=output['after'][:-1]+(output['before'][-1],),
               rng_before=output['rng_before'],rng_after=output['rng_after'])
    op.validate(state,check)
    names=a.obs.groups.cat.categories.tolist()
    assert output['row_totals'][0]==names and output['after'][-1]==['annotation','groups_nhood_enrichment']
    assert len(output['strongest'])==len(names)
    assert output['uns']['annotation']==a.uns['annotation']
    for i,line in enumerate(b['zscore']):
        candidates=[j for j,x in enumerate(line) if np.isfinite(x)]
        want=None if not candidates else names[max(candidates,key=lambda j:line[j])]
        assert output['strongest'][i]==(names[i],want)
        assert output['row_totals'][1][i]==sum(int(t) for t in b['count'][i])

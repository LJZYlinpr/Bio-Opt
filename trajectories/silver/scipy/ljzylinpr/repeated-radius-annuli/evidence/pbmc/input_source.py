"""Locate only the public file named by the Scanpy tutorial within this report."""
import anndata as ad, numpy as np, pandas as pd
from hashlib import sha256
from pathlib import Path
HASH='0db367b991dd95809732b218539ede489bea99113807f62ebd7ccc970025fe38'

def prepare(scenario,seed):
    assert scenario=='observed'
    p=Path(__file__).resolve().parent
    path=p/'pbmc3k_processed.h5ad'
    if not path.is_file():
        report=next(f for f in p.parents if (f/'archive/independent/PROTOCOL.md').is_file())
        path=report/'archive/independent/pbmc3k_processed.h5ad'
    assert sha256(path.read_bytes()).hexdigest()==HASH
    return path,seed

def build(state,counts=True):
    path,seed=state
    d=ad.read_h5ad(path)
    x=d.raw.X.copy()
    assert x.shape==(2638,13714) and x.nnz==2238732 and d.obs.louvain.notna().all()
    if counts:
        y=np.rint(np.expm1(x.data.astype(np.float64)))
        assert np.array_equal(np.log1p(y).astype(np.float32).view(np.uint32),x.data.view(np.uint32))
        x.data=y
        np.testing.assert_array_equal(np.asarray(x.sum(axis=1)).ravel(),d.obs.n_counts.to_numpy())
    obs=d.obs[['louvain']].rename(columns={'louvain':'group'}).copy()
    order=np.random.default_rng(seed).permutation(len(obs))
    return ad.AnnData(x[order],obs=obs.iloc[order].copy(),var=pd.DataFrame(index=d.raw.var_names.copy()))

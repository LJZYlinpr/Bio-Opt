"""Read the public Paul15 file using the Scanpy 1.10.2 feature and label rules."""
import anndata as ad, h5py, numpy as np, pandas as pd, scipy.sparse as sp
from hashlib import sha256
from pathlib import Path
HASH='6161984f758dd464992edc23f1a8ab89b2081600130c6aa93a1ab12b3ada5bfb'

def prepare(scenario,seed):
    assert scenario=='observed'
    p=Path(__file__).resolve().parent
    path=p/'paul15.h5'
    if not path.is_file():
        report=next(f for f in p.parents if (f/'archive/independent/PROTOCOL.md').is_file())
        path=report/'archive/independent/paul15.h5'
    assert sha256(path.read_bytes()).hexdigest()==HASH
    return path,seed

def build(state):
    path,seed=state
    with h5py.File(path,'r') as f:
        x=f['data.debatched'][()]
        assert np.isfinite(x).all() and (x>=0).all() and np.array_equal(x,x.astype(np.float32))
        genes=[s.split(';')[0] for s in f['data.debatched_rownames'][()].astype(str)]
        selected=np.intersect1d(f['info.genes_strings'][()].astype(str),genes)
        indices=pd.Index(genes).get_indexer(selected)
        assert (indices>=0).all() and len(indices)==3451
        names=f['data.debatched_colnames'][()].astype(str)
        clusters=f['cluster.id'][()].flatten().astype(int)
    types=['Ery']*6+'MEP Mk GMP GMP DC Baso Baso Mo Mo Neu Neu Eos Lymph'.split()
    labels=[f'{i}{types[i-1]}' for i in clusters]
    levels=[f'{i+1}{t}' for i,t in enumerate(types)]
    obs=pd.DataFrame({'group':pd.Categorical(labels,categories=levels)},index=names)
    order=np.random.default_rng(seed).permutation(len(obs))
    y=sp.csr_matrix(x[indices].T.astype(np.float32))[order]
    return ad.AnnData(y,obs=obs.iloc[order].copy(),var=pd.DataFrame(index=selected))

import anndata as ad,numpy as np

def points(state):
    path,seed=state
    a=ad.read_h5ad(path)
    order=np.random.default_rng(seed).permutation(a.n_obs)
    x=a.obsm['X_umap'][order]
    assert x.dtype==np.float64 and x.shape==(2638,2) and len(np.unique(x,axis=0))==len(x)
    return x,a.obs.louvain.cat.codes.to_numpy()[order],a.obs.louvain.cat.categories.tolist(),a.obs_names[order].tolist()

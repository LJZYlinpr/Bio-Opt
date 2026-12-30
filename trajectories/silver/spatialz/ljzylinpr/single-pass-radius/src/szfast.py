"""Scoped to the verified ABCA-1 labels, one neighbour per reference and MENDER radius counts."""
import numpy as np
from scipy.sparse import csr_matrix
import importlib, textwrap
mod=importlib.import_module('MENDER.MENDER')
def labels(a,b,key,d1,d2,i1,i2):
    assert d1.shape==d2.shape==i1.shape==i2.shape and d1.shape[1]==1
    assert np.isfinite(d1).all() and np.isfinite(d2).all()
    for frame in (a,b):
        assert all(isinstance(k,str) and k for k in frame.obs[key].unique())
    x=np.asarray(a.obs[key])[i1[:,0]]
    y=np.asarray(b.obs[key])[i2[:,0]]
    w1,w2=1/(d1[:,0]+0.1),1/(d2[:,0]+0.1)
    # Pandas groupby sorts labels before idxmax. Equal labels always return that label.
    pick=(w1>w2) | ((w1==w2)&(x<=y))
    return np.where(pick,x,y).tolist()

def inject(body,gl):
    gl['batch_labels']=labels
    i=body.index('    epsilon = 0.1')
    j=body.index('    adata3.obs[cell_type_key] = sim_celltype',i)
    return body[:i]+'''    if k_neighbors == 1 and add_obs_list is None:
        sim_celltype=batch_labels(adata1,adata2,cell_type_key,distances_1,distances_2,indices_1,indices_2)
    else:
'''+textwrap.indent(body[i:j],'    ')+body[j:]

def radius(self,group_norm=False):
    assert not group_norm and self.count_rep=='s' and self.nn_mode=='radius'
    # Keep the actual ordering of the global category axis, even for locally missing types.
    lookup={s:i for i,s in enumerate(self.ct_unique)}
    idx=np.asarray([lookup[x] for x in self.ct_array])
    n=len(idx)
    one=csr_matrix((np.ones(n,dtype='float64'),(np.arange(n),idx)),shape=(n,len(lookup)))
    prev=np.zeros(one.shape,dtype='float64')
    for s in range(self.n_scales):
        mod.sq.gr.spatial_neighbors(self.adata,coord_type='generic',radius=self.nn_para*(s+1),set_diag=self.include_self)
        graph=self.adata.obsp['spatial_connectivities'].tocsr(copy=True)
        assert graph.has_canonical_format
        graph.eliminate_zeros()
        graph.data.fill(1)
        counts=(graph @ one).toarray()
        self.adata.obsm[f'scale{s}']=counts-prev
        prev=counts
    self.generate_ct_representation()

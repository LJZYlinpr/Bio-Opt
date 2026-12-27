"""Specialization for unnormalized six-scale radius counts. Other modes use prior version."""
import numpy as np
from sklearn.neighbors import NearestNeighbors
from szfast import radius as previous

def radius(self,group_norm=False):
    if group_norm or self.count_rep!='s' or not self.include_self or self.nn_mode!='radius':
        return previous(self,group_norm)
    xy=np.asarray(self.adata.obsm['spatial'])
    labels={k:i for i,k in enumerate(self.ct_unique)}
    ids=np.asarray([labels[v] for v in self.ct_array],dtype=np.int64)
    n,k=len(ids),len(labels)
    # Same sklearn tree as Squidpy. Query outer radius only, bin each edge into its first scale.
    radii=self.nn_para*np.arange(1,self.n_scales+1)
    tree=NearestNeighbors(n_neighbors=6,radius=float(radii[-1]),metric='euclidean').fit(xy)
    hist=np.zeros((n,k,self.n_scales),np.float64)
    for i in range(0,n,1024):
        dists,rows=tree.radius_neighbors(xy[i:i+1024])
        for j,(d,r) in enumerate(zip(dists,rows),i):
            bins=np.searchsorted(radii,d,side='left')
            # Explicit queries include self. Preserve the native transpose of row and column.
            np.add.at(hist,(r,ids[j],bins),1.)
    for i in range(self.n_scales):
        self.adata.obsm[f'scale{i}']=hist[:,:,i].copy()
    self.generate_ct_representation()

def micro(original):
    def work(a,b,q,*args,**kwargs):
        # The pinned MENDER constructor immediately drops X. Avoid copying the expression data.
        small=[z[:,:0].copy() for z in (a,b,q)]
        result=original(*small,*args,**kwargs)
        key=kwargs['micro_env_key']
        for z,r in zip((a,b,q),result):z.obsm[key]=np.asarray(r.obsm[key])
        return a,b,q
    return work

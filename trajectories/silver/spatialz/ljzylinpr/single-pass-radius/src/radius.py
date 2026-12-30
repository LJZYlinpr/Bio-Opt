from pathlib import Path
import hashlib,json,sys
import numpy as np, anndata as ad
import szfast,sznext
from bioopt.watch import stage

def compute(x,route):
    x.obs['cell_class']=x.obs['cell_class'].astype('category')
    impl=szfast.mod.MENDER_single(x,ct_obs='cell_class',random_seed=0)
    impl.set_MENDER_para(n_scales=6,nn_mode='radius',nn_para=15)
    with stage('neighborhood'):
        {"C":szfast.radius, "D":sznext.radius}[route](impl)
    out=impl.adata_MENDER
    def digest(y):
        z=np.ascontiguousarray(y)
        return [str(z.dtype),list(z.shape),hashlib.sha256(z).hexdigest()]
    return dict(x=digest(out.X),scales=[digest(x.obsm['scale'+str(i)]) for i in range(6)],
                xy=digest(out.obsm['spatial']),features=list(out.var_names),labels=list(impl.ct_unique),
                cells=hashlib.sha256(json.dumps(list(out.obs_names)).encode()).hexdigest())

if __name__=='__main__':
    data=ad.read_h5ad('080.h5ad')
    if sys.argv[1]=='small':
        a=data[:1024].copy()
        assert compute(a.copy(),'C')==compute(a.copy(),'D')
        print('Pilot matched',data.shape)
    else:
        Path(sys.argv[2]).write_text(json.dumps(compute(data,sys.argv[1]),sort_keys=True))

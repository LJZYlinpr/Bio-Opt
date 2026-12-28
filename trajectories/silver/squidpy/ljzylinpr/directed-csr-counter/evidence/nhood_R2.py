"""Restricted count-factory substitution for Squidpy 1.6.5, preserving the original warning site."""
import hashlib, random, sys, threading, warnings
from functools import lru_cache
from pathlib import Path
from types import FunctionType
import numpy as np
import pandas as pd
from scipy import sparse
from scipy.spatial import cKDTree
from anndata import AnnData
import squidpy as sq
from squidpy.gr import _nhood as nh

VARIANTS=('baseline','fixed')
SCENARIOS=('small','normal','stress','edge','holdout')
_SOURCE='f97447141dbe9a2280417d4c97a00d0bcac184bde432dc7f5c90fb9af1660f34'
_ORIG=nh.nhood_enrichment
_FACTORY=nh._create_function
_HELPER=nh._nhood_enrichment_helper
_LOCAL=threading.local()

def _directed_counts(indices,indptr,labels,k):
    result=np.zeros((k,k),dtype=np.uint32)
    for row in range(len(labels)):
        source=labels[row]
        for p in range(indptr[row],indptr[row+1]):
            result[source,labels[indices[p]]]+=1
    return result

@lru_cache(maxsize=1)
def _compiled():
    from numba import njit
    return njit(fastmath=False,cache=False)(_directed_counts)

def _factory(n_cls,parallel=False):
    if parallel or not 2<=n_cls<=64:
        return _FACTORY(n_cls,parallel=parallel)
    fn=_compiled()
    def count(indices,indptr,clustering):
        return fn(indices,indptr,clustering,n_cls)
    return count

def _warning_route():
    if (warnings.showwarning is not getattr(warnings,'_showwarning_orig',None)
        or np.geterrcall() is not None or type(vars(nh).get('__warningregistry__',{})) is not dict):
        return False
    sink=getattr(warnings,'_showwarnmsg_impl',None)
    if not (type(getattr(sink,'__self__',None)) is list and getattr(sink,'__name__',None)=='append'):
        code=getattr(sink,'__code__',None)
        if code is None or code.co_filename!=warnings.__file__ or code.co_name!='_showwarnmsg_impl':
            return False
    code=getattr(warnings._showwarnmsg,'__code__',None)
    return code is not None and code.co_filename==warnings.__file__ and code.co_name=='_showwarnmsg'

def _eligible(a,key,library,connectivity,nperm,parallel,seed,copy,jobs,backend,progress):
    if (sys.implementation.name!='cpython' or sys.version_info[:2]!=(3,10)
        or sq.__version__!='1.6.5' or np.__version__!='1.26.4'
        or nh.nhood_enrichment is not _ORIG or sq.gr.nhood_enrichment is not _ORIG
        or nh._create_function is not _FACTORY or nh._nhood_enrichment_helper is not _HELPER
        or _ORIG.__globals__ is not vars(nh)
        or threading.current_thread() is not threading.main_thread() or getattr(_LOCAL,'busy',False)
        or not _warning_route() or type(a) is not AnnData or a.is_view or a.isbacked
        or library is not None or connectivity is not None or type(key) is not str
        or parallel is not False or progress is not False or type(copy) is not bool
        or type(nperm) is not int or nperm<=0 or type(seed) is not int or not 0<=seed<2**32
        or type(jobs) is not int or jobs!=1 or type(backend) is not str or backend!='loky'):
        return False
    try:
        if hashlib.sha256(Path(nh.__file__).read_bytes()).hexdigest()!=_SOURCE:
            return False
    except (OSError,TypeError):
        return False
    if (key not in a.obs or not a.obs.columns.is_unique
        or not isinstance(a.obs[key].dtype,pd.CategoricalDtype)
        or 'spatial_connectivities' not in a.obsp):
        return False
    cat=a.obs[key].cat
    k=len(cat.categories)
    if (not 2<=k<=64 or not 0<len(a)<2**32 or cat.codes.min()<0
        or not all(type(x) is str for x in cat.categories)):
        return False
    g=a.obsp['spatial_connectivities']
    if type(g) is not sparse.csr_matrix or g.shape!=(len(a),len(a)):
        return False
    ptr=g.indptr;ind=g.indices
    return bool(ptr.ndim==ind.ndim==1 and len(ptr)==len(a)+1 and ptr[0]==0
                and ptr[-1]==len(ind)==len(g.data) and len(ind)<2**32
                and not np.any(ptr[1:]<ptr[:-1])
                and (len(ind)==0 or (ind.min()>=0 and ind.max()<len(a))))

def nhood_enrichment(adata,cluster_key,library_key=None,connectivity_key=None,n_perms=1000,
                     numba_parallel=False,seed=None,copy=False,n_jobs=None,backend='loky',
                     show_progress_bar=True,*,variant='fixed',trace=None):
    if variant not in VARIANTS:
        raise ValueError(variant)
    args=(adata,cluster_key,library_key,connectivity_key,n_perms,numba_parallel,seed,copy,n_jobs,backend,show_progress_bar)
    if variant=='baseline' or not _eligible(*args):
        if trace is not None:
            trace('baseline' if variant=='baseline' else 'fallback')
        return nh.nhood_enrichment(*args)
    _LOCAL.busy=True
    try:
        if trace is not None:
            trace('fast')
        # Keep upstream filename, module, control flow and all but one lookup.
        scope=vars(nh).copy()
        scope['_create_function']=_factory
        fn=FunctionType(_ORIG.__code__,scope,_ORIG.__name__,_ORIG.__defaults__,_ORIG.__closure__)
        fn.__kwdefaults__=_ORIG.__kwdefaults__
        try:
            return fn(*args)
        finally:
            # Existing registries share identity. Publish a newly created
            # registry even if the warning was promoted to an exception.
            if '__warningregistry__' in scope:
                vars(nh).setdefault('__warningregistry__',scope['__warningregistry__'])
    finally:
        _LOCAL.busy=False

def solve(data,variant='fixed',trace=None):
    a,n,seed=data
    return nhood_enrichment(a,'groups',n_perms=n,seed=seed,copy=True,n_jobs=1,
                            show_progress_bar=False,variant=variant,trace=trace)

def prepare(scenario,seed):
    """One directed graph per request. Generation performs no enrichment."""
    if scenario not in SCENARIOS:
        raise ValueError(scenario)
    n,k,degree,nperm={'small':(243,5,4,11),'normal':(18201,21,6,73),
          'stress':(35377,27,10,103),'edge':(4,2,3,5),'holdout':(21347,19,9,79)}[scenario]
    rng=np.random.default_rng(seed)
    xy=rng.random((n,2))
    if scenario=='holdout':
        xy[:,0]=xy[:,0]**2
        xy[:,1]+=0.4*np.sin(xy[:,0]*9.)
    ids=cKDTree(xy).query(xy,k=degree+1,workers=1)[1][:,1:]
    g=sparse.csr_matrix((np.ones(ids.size,'f4'),(np.repeat(np.arange(n),degree),ids.ravel())),shape=(n,n))
    y=rng.integers(0,k-int(scenario=='holdout'),size=n)
    y[:k]=np.arange(k)
    if scenario=='edge':
        y=np.array([0,0,1,1])
    cats=pd.Categorical.from_codes(y,categories=[f'group{i:02}' for i in rng.permutation(k)])
    a=AnnData(obs=pd.DataFrame({'groups':cats},index=pd.Index([f'obs_{i}' for i in range(n)],name='cell')))
    a.obsp['spatial_connectivities']=g
    return (a,nperm,seed)

def _path(branch):
    print('BENCH_PATH '+branch,flush=True)

def _snapshot(a):
    s=a.obs.groups.cat
    g=a.obsp['spatial_connectivities']
    return (a.obs_names.name,a.obs_names.tolist(),a.obs.columns.tolist(),s.categories.tolist(),
            s.ordered,s.codes.to_numpy(copy=True),g.shape,g.indptr.copy(),g.indices.copy(),g.data.copy(),list(a.uns.keys()))

def _storage(x):
    return (x.shape,x.dtype.str,x.strides,x.flags.owndata,x.flags.writeable,x.flags.c_contiguous,x.flags.f_contiguous)

def _warnings(seq):
    return [(x.category.__module__,x.category.__name__,str(x.message),x.filename,x.lineno) for x in seq]

def _warning_cases(data,variant):
    a,n,seed=data
    out=[]
    for policy in ['error','ignore','line','default','exempt']:
        b=a.copy()
        with warnings.catch_warnings(record=True) as w:
            warnings.simplefilter('error' if policy=='exempt' else 'always',RuntimeWarning)
            warnings.filterwarnings({'exempt':'ignore','line':'error'}.get(policy,policy),
                                    category=RuntimeWarning,module=r'^squidpy\.gr\._nhood$',
                                    lineno=202 if policy=='line' else 0)
            exc=None
            try:
                result=nhood_enrichment(b,'groups',n_perms=n,seed=seed,copy=False,n_jobs=1,
                        show_progress_bar=False,variant=variant,trace=_path)
            except RuntimeWarning as e:
                result=None
                exc=(type(e).__name__,str(e))
            out.append((policy,result,exc,_warnings(w),_snapshot(b),dict(b.uns)))
    return out

def run(state,variant):
    a,n,seed=state
    before=_snapshot(a)
    rng=(random.getstate(),np.random.get_state())
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter('always')
        result=solve(state,variant,_path)
    cases=_warning_cases(state,variant) if len(a)==4 else []
    return dict(result=result,storage=tuple(_storage(x) for x in result),warnings=_warnings(w),cases=cases,
                before=before,after=_snapshot(a),rng_before=rng,rng_after=(random.getstate(),np.random.get_state()))

def validate(state,output):
    a,n,seed=state
    z,count=output['result']
    g=a.obsp['spatial_connectivities']
    codes=a.obs.groups.cat.codes.to_numpy().astype('i8')
    k=len(a.obs.groups.cat.categories)
    r=np.repeat(codes,np.diff(g.indptr))
    expected=np.bincount(r*k+codes[g.indices],minlength=k*k).reshape(k,k)
    assert np.array_equal(expected,count) and count.dtype==np.uint32
    assert z.shape==count.shape and z.dtype==np.float64
    for lhs,rhs in zip(output['before'],output['after']):
        assert np.array_equal(lhs,rhs)
    lhs,rhs=output['rng_before'],output['rng_after']
    assert lhs[0]==rhs[0] and all(np.array_equal(i,j) for i,j in zip(lhs[1],rhs[1]))
    if len(a)==4:
        assert len(output['cases'])==5 and np.isnan(z).all()
        for policy,result,exc,seen,meta,uns in output['cases']:
            assert result is None
            assert (exc is not None)==(policy in ('error','line'))
            if exc is not None:
                assert not uns and not seen
            else:
                written=uns['groups_nhood_enrichment']
                assert np.array_equal(count,written['count']) and np.isnan(written['zscore']).all()
                assert len(seen)==int(policy=='default')

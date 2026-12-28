"""Scanpy 1.10.2 Wilcoxon. Local namespace, single-block private cache."""
import inspect
import threading
import warnings
import sys
from types import FunctionType
import numpy as np
import pandas as pd
import scanpy as sc
from scanpy.tools import _rank_genes_groups as rg
from anndata import AnnData
from scipy import sparse, stats

VARIANTS = ('baseline', 'fixed')
SCENARIOS = ('small', 'normal', 'stress', 'edge', 'holdout')


def _correction(ranks):
    # Distinct tie blocks strictly increase by doubled rank. Restore
    # upstream zero padding and layout before numpy.power and reduction.
    a = ranks.to_numpy()
    n, m = a.shape
    if not 2 <= n <= 100000 or a.dtype != np.float64 or not np.isfinite(a).all():
        return rg._tiecorrect(ranks)
    counts = np.zeros((n, m), dtype=np.float64)
    for j, values in enumerate(a.T):
        bins = np.bincount((values * 2).astype(np.intp))
        active = bins[bins != 0]
        counts[-len(active):, j] = active
    size = np.float64(n)
    return 1.0 - (counts**3 - counts).sum(axis=0) / (size**3 - size)


def rank_genes_groups(adata, groupby, *args, variant='fixed', _trace=None, **kwargs):
    if variant not in VARIANTS:
        raise ValueError(variant)
    # Only the documented modern keyword interface is specialized.
    # Positional compatibility and extra/old aliases stay with Scanpy.
    accepted = {'method','tie_correct','reference','use_raw','pts','copy','mask_var',
                'groups','n_genes','rankby_abs','key_added','corr_method','layer'}
    if (variant == 'baseline' or args
        or sys.version_info[:2] != (3, 10)
        or np.geterrcall() is not None
        or not _standard_warning_sink()
        or threading.current_thread() is not threading.main_thread()
        or warnings.showwarning is not getattr(warnings,'_showwarning_orig',None)
        or type(vars(rg).get('__warningregistry__', {})) is not dict
        or not kwargs.keys() <= accepted
        or type(kwargs.get('method')) is not str
        or type(kwargs.get('reference','rest')) is not str
        or sc.__version__ != '1.10.2' or
        kwargs.get('method') != 'wilcoxon' or kwargs.get('reference', 'rest') != 'rest'
        or kwargs.get('tie_correct') is not True):
        if _trace is not None:
            _trace('BENCH_PATH', 'baseline' if variant == 'baseline' else 'fallback')
        return sc.tl.rank_genes_groups(adata, groupby, *args, **kwargs)
    if _trace is not None:
        _trace('BENCH_PATH fast')
    # Share only this call's cloned globals, preserving the upstream code and
    # the real warning registry when present. No filters or methods are patched.
    scope = vars(rg).copy()
    def bind(f):
        g = FunctionType(f.__code__, scope, f.__name__, f.__defaults__, f.__closure__)
        g.__kwdefaults__ = f.__kwdefaults__
        return g
    def sync():
        key = '__warningregistry__'
        if key in scope:
            scope[key] = vars(rg).setdefault(key, scope[key])
        elif key in vars(rg):
            scope[key] = vars(rg)[key]
    previous = value = None
    def cached(ranks):
        nonlocal previous, value
        if ranks is not previous:
            previous = None
            value = _correction(ranks)
            previous = ranks
        return value
    scope['_tiecorrect'] = cached
    impl = bind(rg._RankGenes.wilcoxon)
    class LocalRankGenes(rg._RankGenes):
        def wilcoxon(self, tie_correct):
            sync()
            try:
                for item in impl(self, tie_correct):
                    sync()
                    yield item
                    sync()
            finally:
                sync()
    scope['_RankGenes'] = LocalRankGenes
    core = bind(inspect.unwrap(rg.rank_genes_groups))
    try:
        return core(adata, groupby, **kwargs)
    finally:
        sync()
        previous = value = None


def prepare(scenario, seed):
    n, m, g, cutoff = {'small': (84, 37, 3, 4), 'normal': (4000, 2000, 8, 5),
        'stress': (10000, 1103, 12, 7), 'edge': (32, 17, 4, 5),
        'holdout': (4673, 1583, 10, 6)}[scenario]
    rng = np.random.default_rng(seed)
    labels = rng.permutation(n) % g
    x = rng.integers(0, 9, (n, m), dtype=np.uint16)
    x[x < cutoff] = 0
    x[:, 0] = 0
    x[:, 1] = 6
    for j in range(g):
        x[labels == j, 2+j:5+j] += 1
    if scenario == 'holdout':
        x[:, 2:] = rng.negative_binomial(2, .76, size=(n, m-2))
    x = np.log1p(x.astype(np.float32))
    if scenario == 'holdout':
        x[:, 3::9] *= rng.random((n, len(range(3, m, 9))), dtype=np.float32)
        x = sparse.csr_matrix(x)
    if scenario == 'edge':
        labels[:2] = 0
        x[2, -1] = np.nan
    obs = pd.DataFrame({'population': pd.Categorical([f'T{i}' for i in labels])},
                       index=[str(i) for i in range(n)])
    return AnnData(x, obs=obs), ('T1' if scenario == 'edge' else 'rest')


def pack(result):
    out = {}
    for key, value in result.items():
        if isinstance(value, pd.DataFrame):
            out[key] = (value.index.tolist(), value.columns.tolist(),
                        str(value.index.dtype), str(value.columns.dtype), value.to_numpy())
        elif isinstance(value, np.recarray):
            out[key] = {str(k): (value[k].tolist() if value[k].dtype.hasobject
                                else np.asarray(value[k])) for k in value.dtype.names}
        else:
            out[key] = value
    return out


def run(state, variant):
    adata, ref = state
    data = adata.copy()
    rank_genes_groups(data, 'population', variant=variant, _trace=print, method='wilcoxon',
                      tie_correct=True, use_raw=False, pts=True, reference=ref)
    result = pack(data.uns['rank_genes_groups'])
    if ref == 'T1':
        result = {'explicit_reference': result, 'warning_cases': _warning_cases(variant)}
    return result


def validate(state, output):
    adata, ref = state
    if ref == 'T1':
        for policy, (exc, seen, values) in output['warning_cases'].items():
            if policy == 'module':
                assert exc[0] == 'RuntimeWarning' and list(values) == ['params']
            else:
                assert exc is None and 'scores' in values
                assert any(q[1] == 358 for q in seen)
        output = output['explicit_reference']
    assert output['params']['reference'] == ref
    assert output['params']['method'] == 'wilcoxon'
    expected = [k for k in adata.obs.population.cat.categories if k != ref]
    assert list(output['names']) == expected
    for key in expected:
        names, scores = output['names'][key], output['scores'][key]
        assert sorted(names) == sorted(adata.var_names)
        assert (np.diff(scores) <= 0).all() and scores.dtype == np.float32
        p, q = output['pvals'][key], output['pvals_adj'][key]
        assert p.dtype == q.dtype == np.float64
        assert np.all((0 <= p) & (p <= q) & (q <= 1))
        assert p[names.index('0')] == p[names.index('1')] == 1


def _warning_cases(variant):
    cases = {}
    for policy in ('module', 'always'):
        data = AnnData(sparse.csr_matrix(np.log1p(np.array([[1,0,0],[2,0,0],[0,1,0],[0,2,0]], dtype='f'))),
            obs=pd.DataFrame({'g':pd.Categorical(['a','a','b','b'])}, index=list('wxyz')))
        with warnings.catch_warnings(record=True) as w:
            warnings.simplefilter('always')
            if policy == 'module':
                warnings.filterwarnings('error', category=RuntimeWarning, module=r'^scanpy\.tools\._rank_genes_groups$')
            exc = None
            try:
                rank_genes_groups(data, 'g', variant=variant, _trace=print, method='wilcoxon',
                                  tie_correct=True, use_raw=False, pts=True, key_added='de')
            except RuntimeWarning as error:
                exc = (type(error).__name__, str(error))
        cases[policy] = (exc, [(q.filename,q.lineno,q.category.__name__,str(q.message)) for q in w], pack(data.uns['de']))
    return cases


def _standard_warning_sink():
    sink = getattr(warnings, '_showwarnmsg_impl', None)
    if type(getattr(sink, '__self__', None)) is list and getattr(sink, '__name__', None) == 'append':
        return True
    code = getattr(sink, '__code__', None)
    return (code is not None and code.co_filename == warnings.__file__
            and code.co_name == '_showwarnmsg_impl')

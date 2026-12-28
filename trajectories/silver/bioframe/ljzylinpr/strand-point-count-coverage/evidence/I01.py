"""Bioframe 0.8.0 count_overlaps. All index construction in solve."""
import numpy as np
import pandas as pd
import bioframe as bf
from bioframe.core.specs import _get_default_colnames

import re,warnings
ID='I01'
VARIANTS=('baseline','fixed')
SCENARIOS=('small','normal','stress','edge','holdout')

def tables(seed,n,m,span,width,groups=4,points=False,nullable=False):
    rng=np.random.default_rng(seed)
    def make(k):
        s=rng.integers(0,span,k)
        d=pd.DataFrame(dict(chrom=rng.choice([f'chr{i}' for i in range(groups)],k),
            start=s,end=s+rng.integers(max(1,width//8),width,k),
            strand=rng.choice(['+','-'],k),row=np.arange(k)),
            index=pd.Index(np.arange(k)+73,name='original'))
        if points:d.iloc[::31,2]=d.iloc[::31,1].to_numpy()
        if nullable:d=d.astype({'start':'Int64','end':'Int64'})
        for dt in d.dtypes:
            if isinstance(dt,pd.Int64Dtype):
                assert dt.index_class is pd.Index
        return d
    a,b=make(n),make(m)
    a.iloc[:2,:4]=[['chr0',0,5,'+'],['absent',2,5,'-']]
    b.iloc[:3,:4]=[['chr0',5,8,'+'],['chr0',4,9,'+'],['chr0',4,9,'+']]
    if points:
        a.iloc[2:4,:4]=[['chr0',5,5,'+'],['chr0',5,5,'-']]
        b.iloc[3,:4]=['chr0',5,5,'+']
    return a,b

def prepare(scenario,seed):
    state=_tables_for(scenario,seed)
    # Materialize only public input type descriptors. pandas adds lazy dtype
    # fields to pickles on first inspection, including for empty arrays.
    # No data-dependent indexing, grouping or candidate work occurs here.
    for a,b,_ in state:
        for frame in (a,b):
            for dt in frame.dtypes:
                if isinstance(dt,pd.Int64Dtype):
                    assert dt.numpy_dtype==np.dtype('int64') and dt.kind=='i' and dt.index_class is pd.Index
    return state

def _tables_for(scenario,seed):
    if scenario=='normal':return [(*tables(seed,100000,180000,16000000,6800),{})]
    if scenario=='stress':return [(*tables(seed,300000,500000,40000000,4300,4,True,True),{'on':['strand']})]
    if scenario=='holdout':return [(*tables(seed,138013,227009,11900000,6200,7,True,True),{'on':['strand']})]
    a,b=tables(seed,19,33,41,12,2,True,True)
    if scenario=='small':return [(a,b,{'on':['strand']}),(*tables(seed,13,22,28,8),{})]
    a.index=np.arange(len(a))//2*7
    b.index=np.arange(len(b))//2*7
    a.iloc[4:6,:4]=[['chr0',-10,0,'+'],['chr0',0,0,'+']]
    b.iloc[4:6,:4]=[['chr0',-1,0,'+'],['chr0',0,0,'+']]
    bad=a.copy()
    bad.iloc[0,1]=10
    null=a.copy()
    null.iloc[-1,:3]=[None,pd.NA,pd.NA]
    ref=b.copy()
    ref.index=ref.index.astype('str')+'q'
    missing=b.copy()
    missing.iloc[-1,3]=None

    def single(name):
        return pd.DataFrame(dict(chrom=[name],start=[0],end=[1]),index=[7])
    common=[(single(x),single(y),{}) for x,y in [('x','x\0'),('x\0','x\0'),('chr-2','chr-2')]]
    common.extend([(single('x'),single('x'),{'return_input':False}),
                   (a.astype({'chrom':'category'}),b,{}),(a.astype({'chrom':'string'}),b,{}),
                   (a.assign(start=a.start+2**53,end=a.end+2**53),b,{})])
    return common+[(a,b,{'return_input':False}),(a,b,{'on':['strand']}),
            (bad,b,{}),(null,b,{}),(a,ref,{}),(a,b.iloc[:0],{}),
            (a.iloc[:0],b,{}),(a,b,{'on':'strand'}),(a,b,{'on':['missing']}),
            (a,b,{'suffixes':('_aa','_bb')}),(a,missing,{'on':['strand']}),(a.assign(count=1),b,{})]

def vector(x):
    if isinstance(x.dtype,pd.CategoricalDtype):
        cat=x.array
        return ('category',cat.codes,vector(cat.categories),bool(cat.ordered),np.asarray(x.isna()))
    if isinstance(x.dtype,pd.StringDtype):
        return ('string',x.dtype.storage,[None if t is pd.NA else t for t in x],np.asarray(x.isna()))
    if str(x.dtype)=='Int64':
        return (str(x.dtype),x.to_numpy(dtype=np.int64,na_value=0),np.asarray(x.isna()))
    if x.dtype==object:
        z=x.to_numpy()
        if pd.api.types.infer_dtype(z,skipna=False)=='string' and all(type(t)==str and not t.endswith('\0') for t in z):
            return ('object',np.asarray(z,dtype='U'))
        return ('object',[None if t is pd.NA else t for t in z],np.asarray(x.isna()),[type(t).__name__ for t in z])
    return (str(x.dtype),x.to_numpy())

def pack(d):
    return dict(shape=d.shape,columns=d.columns.tolist(),column_name=d.columns.name,
        index=(type(d.index).__name__,d.index.name,vector(d.index)),
        values=[vector(d.iloc[:,i]) for i in range(len(d.columns))])

def basic_checks(a,b,kw):
    if set(kw)-{'return_input','on'} or type(kw.get('return_input',True))!=bool:return False
    on=kw.get('on')
    if on is not None and not (type(on)==list and len(on)==1 and type(on[0])==str and on[0]=='strand'):return False
    if tuple(_get_default_colnames())!=('chrom','start','end'):return False
    if a is b or type(a)!=pd.DataFrame or type(b)!=pd.DataFrame:return False
    if str(b.index.dtype)!='int64' or b.index.name in ['chrom','strand']:return False
    keys=['chrom']+(on or [])
    for d in (a,b):
        if not len(d) or not d.columns.is_unique or {'count','index','index_'}.intersection(d.columns) or isinstance(d.columns,pd.MultiIndex):return False
        if not set(keys+['start','end']).issubset(d.columns):return False
        for k in keys:
            if d[k].dtype!=object or pd.api.types.infer_dtype(d[k],skipna=False)!='string':return False
        for k in ('start','end'):
            if str(d[k].dtype) not in ('int64','Int64') or d[k].hasnans:return False
        if (d.start>d.end).any() or d.end.max()>=2**61 or d.start.min()<=-(2**61):return False
    return True

_NAME=re.compile(r'[A-Za-z0-9][A-Za-z0-9_.:+-]{0,127}',re.ASCII)

def labels(s,chrom):
    if s.dtype!=np.dtype('O'):return False
    values=s.to_numpy(copy=False)
    if not all(type(x) is str for x in values):return False
    unique=set(values)
    if chrom:return all(_NAME.fullmatch(x) is not None for x in unique)
    return unique.issubset({'+','-','.'})

def eligible(key,a,b,kw):
    if bf.__version__!='0.8.0' or pd.__version__!='2.2.3' or np.__version__!='1.26.4':return False
    if type(a) is not pd.DataFrame or type(b) is not pd.DataFrame or a is b:return False
    allow={'I01':{'on','return_input'},'I02':{'return_input'},
           'I03':{'k','ignore_upstream','ignore_downstream','ignore_overlaps','direction_col'}}[key]
    if any(type(k) is not str or k not in allow for k in kw):return False
    if kw.get('return_input',True) is not True:return False
    if pd.options.mode.copy_on_write is not False:return False
    for d in (a,b):
        if d.empty or d.attrs or not d.flags.allows_duplicate_labels:return False
        if type(d.columns) is not pd.Index or d.columns.name is not None:return False
        if not d.columns.is_unique or not all(type(c) is str for c in d.columns):return False
        extra=set(d.columns)-{'chrom','start','end','row','strand'}
        if key=='I02' and d is a:extra.discard('count')
        if extra or not {'chrom','start','end'}.issubset(d.columns):return False
        if type(d.index) not in (pd.Index,pd.RangeIndex) or d.index.dtype!=np.dtype('int64'):return False
        if d.index.name is not None and (type(d.index.name) is not str or d.index.name in d.columns or
                                         _NAME.fullmatch(d.index.name) is None):return False
        if d.index.min()<=-(2**51) or d.index.max()>=2**51:return False
        if not labels(d.chrom,True) or ('strand' in d and not labels(d.strand,False)):return False
        if 'row' in d and d.row.dtype!=np.dtype('int64'):return False
        if 'count' in d and (str(d['count'].dtype)!='Int64' or d['count'].hasnans):return False
        for col in ['start','end']:
            s=d[col]
            if str(s.dtype) not in ('int64','Int64') or s.hasnans:return False
            if s.min()<=-(2**31) or s.max()>=2**31:return False
    return basic_checks(a,b,kw)


def supported(a,b,kw):
    try:return eligible(ID,a,b,kw)
    except (ValueError,KeyError,IndexError,TypeError,AttributeError,OverflowError):return False

def solve(a,b,variant,**kw):
    return dispatch(a,b,variant,kw,False)

def dispatch(a,b,variant,kw,trace):
    if variant not in VARIANTS:raise ValueError(variant)
    if variant=='baseline':
        if trace:print('BENCH_PATH baseline')
        return bf.count_overlaps(a,b,**kw)
    if not supported(a,b,kw):
        if trace:print('BENCH_PATH fallback')
        return bf.count_overlaps(a,b,**kw)
    if trace:print('BENCH_PATH fast')
    a.reset_index(inplace=True,drop=True)
    keys=['chrom']+(kw.get('on') or [])
    counts=np.zeros(len(a),dtype=np.int64)
    arrays=[d[k].to_numpy(dtype=np.int64) for d in (a,b) for k in ('start','end')]
    left,right,starts,ends=arrays
    right=right+(right==left)
    ends=ends+(starts==ends)
    refs=b.groupby(keys,sort=False).indices
    for chrom,i in a.groupby(keys,sort=False).indices.items():
        if chrom not in refs:continue
        j=refs[chrom]
        counts[i]=np.searchsorted(np.sort(starts[j]),right[i],side='left')-np.searchsorted(np.sort(ends[j]),left[i],side='right')
    result=pd.DataFrame({'count':pd.array(counts,dtype='Int64')})
    if kw.get('return_input',True):result=pd.concat([a,result],axis=1)
    return result

def expected_error(a,b,kw):
    return not len(a) or not len(b) or (a.start>a.end).any() or a.chrom.isna().any() or b.index.dtype==object or kw.get('on') in ('strand',['missing'])

def execute(case,variant):

    a0,b0,kw=case
    a,b=a0.copy(),b0.copy()
    # The empty extension-array frame assertions may cache inferred dtypes. Never
    # pass either of the caller-owned frames into those assertions.
    expected_a,expected_b=a.copy().reset_index(drop=True),b.copy()
    with warnings.catch_warnings(record=True) as messages:
        warnings.simplefilter('always')
        err=None
        try:
            result=dispatch(a,b,variant,kw,True)
        except Exception as exc:
            if not expected_error(a,b,kw):raise
            result=type(exc).__module__+'.'+type(exc).__qualname__
            err=str(exc)
    pd.testing.assert_frame_equal(a,expected_a,check_exact=True)
    pd.testing.assert_frame_equal(b,expected_b,check_exact=True)
    if isinstance(result,str):value,flags=result,None
    else:
        value=pack(result)
        arr=result.iloc[:,-1].to_numpy(copy=False)
        flags=dict(owns=bool(arr.flags.owndata),write=bool(arr.flags.writeable),strides=arr.strides)
    return dict(result=value,index_after=(type(a.index).__name__,a.index.name,a.index.to_numpy()),
        public_flags=flags,error=err,warnings=[(x.category.__name__,str(x.message)) for x in messages])
def run(state,variant):
    return [execute(case,variant) for case in state]

def validate(state,output):
    assert len(output)==len(state)
    for (a,b,kw),obj in zip(state,output):
        typ,name,index=obj['index_after']
        assert typ=='RangeIndex' and name is None and np.array_equal(index,np.arange(len(a)))
        z=obj['result']
        if isinstance(z,str):
            assert expected_error(a,b,kw)
            continue
        assert z['columns']==(list(a) if kw.get('return_input',True) else [])+['count']
        if kw.get('return_input',True) is False and 'public_flags' in obj:
            assert not obj['public_flags']['owns']
        dtype,count,mask=z['values'][-1]
        assert dtype=='Int64' and not mask.any() and len(count)==len(a) and (count>=0).all()
        if len(b)==1 and b.chrom.iloc[0].endswith(chr(0)):
            assert len(a)==1 and count[0]==int(a.chrom.iloc[0]==b.chrom.iloc[0])
            continue
        left=b.start.to_numpy('int64')
        right=b.end.to_numpy('int64')
        for i,h in enumerate(a.iloc[:min(len(a),12)].itertuples()):
            ok=(b.chrom.to_numpy()==h.chrom)&(left<max(h.end,h.start+1))&(np.maximum(right,left+1)>h.start)
            if kw.get('on'):ok &= b.strand.to_numpy()==h.strand
            assert count[i]==ok.sum(),(i,count[i],ok.sum())

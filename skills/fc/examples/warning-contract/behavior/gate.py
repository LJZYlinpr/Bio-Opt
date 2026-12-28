"""Optional trusted behavior gate. No values here are performance evidence."""
import sys,os,json,subprocess,tempfile
from pathlib import Path
HERE=Path(__file__).resolve().parent
CASES=('demo_same','demo_moved','demo_partial','demo_changed_args','demo_line','demo_message','demo_category','demo_reverse','demo_exc_type')
def checked_run(case,variant,seed,limit=90):
    if case not in CASES or variant not in ('baseline','candidate'):raise ValueError('unknown case or variant')
    with tempfile.TemporaryDirectory() as tmp:
        try:
            cp=subprocess.run([sys.executable,'-B','-S',str(HERE/'record.py'),case,variant,str(seed)],cwd=tmp,
                env={**os.environ,'TMPDIR':tmp,'PYTHONHASHSEED':'42','CUDA_VISIBLE_DEVICES':''},
                stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=limit,check=False)
        except subprocess.TimeoutExpired:raise RuntimeError('behavior worker timed out') from None
    if cp.returncode:raise RuntimeError('behavior worker failed, status '+str(cp.returncode))
    if cp.stderr:raise RuntimeError('unexpected diagnostic output')
    def fields(pairs):
        data=dict(pairs)
        if len(data)!=len(pairs):raise ValueError('duplicate fields')
        return data
    try:d=json.loads(cp.stdout, object_pairs_hook=fields)
    except Exception:raise ValueError('invalid behavior envelope') from None
    if (d.get('case'),d.get('arm'),d.get('seed'),d.get('version'))!=(case,variant,seed,1):
        raise ValueError('inconsistent behavior header')
    values=d['values']
    if not isinstance(values,dict):raise ValueError("missing behavior values")
    if list(values)!=['always','default','module','once','ignore','module_error','line_error','module_ignore','error','exempt']:
        raise ValueError('required policies missing')
    for seq in values.values():
        if len(seq)!=3:raise ValueError('incomplete call sequence')
        for row in seq:
            if set(row)!={"warnings","exception","before","partial_state","downstream","registry","consumer_warnings","after"}:
                raise ValueError("missing behavior field")
            if row["exception"] is None:
                if row["downstream"] is None:raise ValueError("missing consumer output")
            elif not row["exception"].get("type") or not row["exception"].get("args") or row["downstream"] is not None:
                raise ValueError("invalid exception outcome")
            if not row.get('before') or not row.get('partial_state') or not row.get('after'):raise ValueError('missing projected state')
            for w in row['warnings']+row['consumer_warnings']:
                if set(w)!={'module','file','source','line','message','category'}:
                    raise ValueError('missing warning field')
                if not isinstance(w['message'],str) or not w['category'] or type(w['line']) is not int:
                    raise ValueError('incomplete warning description')
                if not w['module'] or not w['file'] or not w['source'] or w['line']<1:raise ValueError('unknown warning source')
    if not values['always'][2]['warnings']:raise ValueError('missing native control')
    return values
def first_difference(a,b,path=()):
    if type(a)!=type(b):return path+('type',)
    if type(a) in (list,dict):
        keys=list(a) if type(a) is dict else list(range(len(a)))
        if type(a) is dict and keys!=list(b):return path+('keys',)
        if len(a)!=len(b):return path+('length',)
        for k in keys:
            p=first_difference(a[k],b[k],path+(k,))
            if p is not None:return p
    elif a!=b:return path
    return None

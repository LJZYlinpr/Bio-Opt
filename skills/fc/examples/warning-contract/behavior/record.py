"""Trusted, single-process helper; never use on arbitrary third-party code or private inputs."""
import sys,json,re,hashlib,warnings,struct
from pathlib import Path
HERE=Path(__file__).resolve().parent
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
def name(cls):return cls.__module__+'.'+cls.__qualname__
def canonical(x):
    if x is None:return ['none']
    if type(x) is str:return ['s',x]
    if type(x) is bool:return ['b',x]
    if type(x) is int:return ['i',str(x)]
    if type(x) is bytes:return ['bytes',x.hex()]
    if type(x) is float:return ['f64',struct.pack('>d',x).hex()]
    if type(x) in (tuple,list):return [name(type(x)),[canonical(z) for z in x]]
    if type(x) is dict:return ['dict',[[canonical(k),canonical(v)] for k,v in x.items()]]
    raise ValueError('unreviewed field type')
def identify(w,allowed):
    file=Path(w.filename)
    if not file.is_absolute() or not file.is_file() or file not in allowed:raise ValueError('unregistered warning file')
    module,root,rel,pin=allowed[file]
    if root/rel!=file or sha(file)!=pin:raise ValueError('unexpected deployment or source change')
    matches=[]
    for key,m in tuple(sys.modules.items()):
        if m is None:continue
        loc=vars(m).get('__file__') if hasattr(m,'__dict__') else None
        if isinstance(loc,str) and (loc==str(file) or (loc.endswith('/'+file.name) and Path(loc).is_file() and Path(loc).samefile(file))):matches.append(key)
    if matches!=[module]:raise ValueError('ambiguous or missing module')
    if w.lineno<=0:raise ValueError('unknown source line')
    return dict(category=name(w.category),message=str(w.message),module=module,file=rel,source=pin,line=w.lineno)
def rules(policy,module,line):
    warnings.resetwarnings()
    warnings.simplefilter('default')
    target=dict(category=RuntimeWarning,module='^'+re.escape(module)+'$')
    if policy in ('always','error','once','module','ignore'):warnings.simplefilter(policy)
    elif policy=='module_error':warnings.filterwarnings('error',**target)
    elif policy=='line_error':warnings.filterwarnings('error',category=RuntimeWarning,lineno=line)
    elif policy=='module_ignore':warnings.filterwarnings('ignore',**target)
    elif policy=='exempt':
        warnings.simplefilter('error',RuntimeWarning)
        warnings.filterwarnings('ignore',**target)
    elif policy!='default':raise ValueError(policy)
def demo(kind,seed):
    import demo_api,demo_alt
    modules=[demo_api,demo_alt]
    known={Path(m.__file__):(m.__name__,HERE,m.__name__+'.py',sha(Path(m.__file__))) for m in modules}
    def step(native):
        obj={'input':[seed%13,3]}
        f=demo_api.operation if native else getattr(demo_alt,kind)
        return obj,lambda:f(obj),lambda r:r,lambda:obj
    return 'demo_api',demo_api.operation.__code__.co_firstlineno+3,known,step
def registration(module):
    source=vars(sys.modules[module])
    if '__warningregistry__' not in source:return None
    entries=[]
    for key,value in source['__warningregistry__'].items():
        if key=='version':continue
        if type(key) is not tuple or len(key) not in (2,3):raise ValueError('unknown warning registry format')
        entries.append([str(key[0]),name(key[1]),key[2] if len(key)>2 else None,bool(value)])
    return entries
def collect(case,variant,seed):
    build=demo
    module,line,allowed,step=build(case.split('_',1)[1],seed)
    result={}
    for policy in ('always','default','module','once','ignore','module_error','line_error','module_ignore','error','exempt'):
        seq=[]
        with warnings.catch_warnings(record=True) as ws:
            rules(policy,module,line)
            for i in range(3):
                native=variant=='baseline' or i==2
                obj,invoke,consume,snapshot=step(native)
                before=canonical(snapshot());start=len(ws)
                err=None;v=None
                try:v=invoke()
                except Warning as ex:
                    err=dict(type=name(type(ex)),args=canonical(ex.args))
                post=canonical(snapshot())
                end=len(ws)
                out=canonical(consume(v)) if err is None else None
                seq.append(dict(warnings=[identify(w,allowed) for w in ws[start:end]],exception=err,
                    before=before,partial_state=post,downstream=out,registry=registration(module),
                    consumer_warnings=[identify(w,allowed) for w in ws[end:]],after=canonical(snapshot())))
        result[policy]=seq
    for index in ((0,1,2) if variant=='baseline' else (2,)):
        if not result['always'][index]['warnings'] or result['module_error'][index]['exception'] is None:
            raise ValueError('missing positive control')
        if result['exempt'][index]['exception'] is not None:raise ValueError('native exemption failed')
    return result
if __name__=='__main__':
    import contextlib,io
    case,arm,seed=sys.argv[1:];seed=int(seed)
    with contextlib.redirect_stdout(io.StringIO()):
        values=collect(case,arm,seed)
    sys.stdout.write(json.dumps(dict(version=1,case=case,arm=arm,seed=seed,values=values),separators=(',',':')))

from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
"""In-memory fault injection for the parent and attribution checks, no untrusted programs."""
from unittest.mock import patch
from types import SimpleNamespace
from pathlib import Path
import warnings,json,sys,subprocess
from behavior import gate,record
sys.path.insert(0,str(record.HERE))
import demo_api
def must_fail(label,fn):
    try:fn()
    except (RuntimeError,ValueError,TypeError,KeyError) as e:
        print(label,type(e).__name__);return
    raise AssertionError(label)
def main():
    p=Path(demo_api.__file__)
    w=warnings.WarningMessage(RuntimeWarning('contract'),RuntimeWarning,str(p),4)
    _,_,allow,_=record.demo('same',23)
    assert record.identify(w,allow)['module']=='demo_api'
    must_fail('missing_source',lambda:record.identify(w,{}))
    sys.modules['alias_for_test']=demo_api
    try:must_fail('ambiguous_source',lambda:record.identify(w,allow))
    finally:del sys.modules['alias_for_test']
    call=lambda:gate.checked_run('demo_same','baseline',23)
    for mode,code,out in [('crash',-9,b''),('partial',0,b'{'),('empty',0,b'{}'),('no_policies',0,json.dumps(dict(case='demo_same',arm='baseline',seed=23,version=1,values={})).encode())]:
        with patch.object(gate.subprocess,'run',return_value=SimpleNamespace(returncode=code,stdout=out,stderr=b'')):must_fail(mode,call)
    with patch.object(gate.subprocess,'run',side_effect=subprocess.TimeoutExpired('fixture',1)):must_fail('timeout',call)
    a=call()
    assert len(a['always'][0]['warnings'])==2 and not a['default'][1]['warnings'] and not a['default'][2]['warnings']
    assert a['error'][0]['exception'] and not a['exempt'][0]['exception']
    import copy
    for label in ('downstream','registry','partial_state','message','category','source'):
        broken=copy.deepcopy(a)
        record0=broken['always'][0]
        if label in record0:del record0[label]
        else:del record0['warnings'][0][label]
        raw=json.dumps(dict(case='demo_same',arm='baseline',seed=23,version=1,values=broken)).encode()
        with patch.object(gate.subprocess,'run',return_value=SimpleNamespace(returncode=0,stdout=raw,stderr=b'')):
            must_fail('removed_'+label,call)
    print('positive controls and native default deduplication OK')
if __name__=='__main__':
    if not __debug__:raise RuntimeError('Do not run these tests with -O')
    main()

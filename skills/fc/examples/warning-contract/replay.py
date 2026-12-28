from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
"""Non-timing behavior regression. Group status is about the gate, not target eligibility."""
from behavior.gate import checked_run,first_difference,CASES
import sys,json
def compare(case,seed):
    a,b,c=[checked_run(case,v,seed) for v in ('baseline','baseline','candidate')]
    if first_difference(a,b) is not None:raise ValueError('unstable baseline')
    diffs={k:first_difference(a[k],c[k]) for k in a}
    first=first_difference(a,c)
    expected=case in ('demo_same',)
    row=dict(case=case,seed=seed,expected_equal=expected,equal=first is None,first=first,by_policy=diffs,
        native_default=[len(x['warnings']) for x in a['default']],candidate_default=[len(x['warnings']) for x in c['default']],
        after_native=a['module_error'][-1]==c['module_error'][-1],
        native_select=a['module_error'][0]['exception'],candidate_select=c['module_error'][0]['exception'],
        native_warning=a['always'][0]['warnings'][0],candidate_warning=c['always'][0]['warnings'][0])
    print(json.dumps(row),flush=True)
    if expected!=(first is None):raise ValueError('wrong gate verdict')
if __name__=='__main__':
    if not __debug__:raise RuntimeError('Do not run these tests with -O')
    
    for case in (sys.argv[1:] or CASES):
        for seed in (13,227):compare(case,seed)

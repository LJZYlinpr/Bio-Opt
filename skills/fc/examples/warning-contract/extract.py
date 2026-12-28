from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
import json,sys
from pathlib import Path
from behavior.gate import CASES
if not __debug__:raise RuntimeError('Do not run these tests with -O')
root=Path(sys.argv[1]);data={}
for key in CASES:
    x=json.loads((root/'NEW-RUN/cases'/(key+'.json')).read_text())
    ok=key in ('demo_same',)
    if ok:
        assert x['status'] in ('no_clear_gain','screen_gain') and len(x['pairs'])==4
        assert {r['seed'] for r in x['samples']}=={13,227}
    else:assert x['status']=='mismatch'
    assert x['observed'] and x['candidate_observed']
    assert all('checked_run' in k or 'gate.py' in k for k in x['observed'])
    data[key]={'behavior':'equal' if ok else 'different','native_samples':sum(r['variant']=='baseline' for r in x['samples']),
        'other_samples':sum(r['variant']=='candidate' for r in x['samples']),'child_profile':'not_in_FC','failure':x.get('error')}
print(json.dumps(data,indent=2))

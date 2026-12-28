"""Candidate Python tracing and legacy follow-up receipts."""
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from bioopt.fc_inventory import same_baseline, validate_pass
from bioopt.fc_worker import digest

HERE = Path(__file__).resolve().parent
FIX = HERE/'fixtures/fc_probe'


def read(path):
    return json.loads(path.read_text())


class Traces(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.d = Path(cls.tmp.name)
        cls.cli('scan', FIX/'src', '--package', '.', '--out', 'scan')
        cls.run_suite('adapter', 'run')
        cls.report = read(cls.d/'run/summary.json')
        cls.spec = read(cls.d/'run/manifest.json')
        cls.registry = read(cls.d/'run/registry.json')

    @classmethod
    def cli(cls, *args):
        cmd = [sys.executable, '-B', '-m', 'bioopt', 'fc', *map(str,args)]
        env = dict(os.environ, PYTHONHASHSEED='17', PYTHONDONTWRITEBYTECODE='1',
                   PYTHONPATH=str(HERE.parent/'src'))
        p = subprocess.run(cmd, cwd=cls.d, capture_output=True, text=True, timeout=60, env=env)
        if p.returncode:
            raise AssertionError((cmd,p.returncode,p.stdout,p.stderr))
        return json.loads(p.stdout)

    @classmethod
    def run_suite(cls, adapter, name):
        return cls.cli('run','--scan','scan','--adapter',FIX/(adapter+'.py'),'--no-monitor',
                       '--seed','37','--seed','71','--out',name)

    def test_profile_and_pair_order(self):
        row = self.report['cases']['run/special']
        self.assertEqual(row['worker_hashseed'], '42')
        self.assertEqual([p['order'][0] for p in row['pairs']], ['baseline','candidate']*2)
        actual = [s.split()[2:] for s in (self.d/'run/attempt-0001.log').read_text().splitlines()
                  if s.startswith('PROBE special ')]
        expected = [[s['variant'],str(s['seed']),str(int(s['profiled']))] for s in row['samples']]
        self.assertEqual(actual, expected)
        self.assertEqual([r[-1] for r in actual], list('1010000')*2)
        changed = copy.deepcopy(row)
        for s in changed['samples']:
            if s['profiled']:
                s['seconds'] = 1e6
        validate_pass(changed,self.spec,self.registry['special'])

    def test_coverage_and_fallback(self):
        r = self.report
        compare = r['trace_comparison']['cases']
        def names(k, field):
            return {v.split(':')[-1] for v in compare['run/'+k][field]}
        self.assertEqual(names('special','candidate_only'), {'wrapper','alternate'})
        self.assertEqual(names('special','baseline_only'), {'original'})
        self.assertEqual(names('special','shared'), {'consumer'})
        self.assertEqual(names('fallback','candidate_only'), {'wrapper'})
        self.assertEqual(names('fallback','shared'), {'consumer','original'})
        self.assertEqual(r['counts']['observed'],2)
        self.assertEqual(r['counts']['verified'],2)
        for label in ('external','failed','mismatch','original'):
            self.assertEqual(compare['run/'+label]['status'],'unknown')
        self.assertEqual(r['cases']['run/failed']['status'],'candidate_error')
        self.assertFalse(r['cases']['run/failed']['trace_calls'][-1]['complete'])
        self.assertTrue(r['cases']['run/failed']['candidate_observed'])
        self.assertEqual(compare['run/after']['status'],'compared')
        self.assertEqual(r['cases']['run/mismatch']['status'],'mismatch')
        calls = r['cases']['run/mixed']['trace_calls']
        self.assertEqual([next(iter(c['modes'].values())) for c in calls[1::2]],
                         [['new'],['fallback']])

    def test_conflicts(self):
        def check(change, label='special'):
            r = copy.deepcopy(self.report['cases']['run/'+label])
            change(r)
            with self.assertRaises((KeyError,ValueError)):
                validate_pass(r,self.spec,self.registry[label])
        check(lambda r:r.pop('trace_version'))
        check(lambda r:r.update(worker_hashseed='17'))
        check(lambda r:r['trace_calls'].pop())
        check(lambda r:r['trace_calls'][1].update(seed=71))
        check(lambda r:r['trace_calls'][1].update(observed=['nonexistent']))
        check(lambda r:r['trace_calls'][1].update(complete=False))
        check(lambda r:r['trace_calls'][1].update(modes={}))
        check(lambda r:r['samples'][3].update(profiled=True))
        check(lambda r:r['samples'][2].update(profiled=False))
        check(lambda r:r.update(candidate_observed=[]))
        check(lambda r:r['trace_calls'].pop(),'failed')
        check(lambda r:r['samples'][0].update(numpy_chars=1))

    def test_old_receipt_and_first_followup(self):
        old = read(FIX/'old.json')
        out = self.d/'old'
        (out/'cases').mkdir(parents=True)
        for file,k in [('cases/special','case'),('registry','registry'),('manifest','manifest')]:
            (out/(file+'.json')).write_text(json.dumps(old[k]))
        counts = self.cli('report','--scan','scan','old','--out','base.json')
        self.assertEqual(counts,old['counts'])
        self.assertEqual(read(self.d/'base.json')['trace_comparison']['cases']['old/special']['status'],
                         'unknown')
        self.run_suite('new','new')
        self.cli('report','--scan','scan','old','--followup','new','--out','follow.json')
        merged = read(self.d/'follow.json')
        self.assertEqual(merged['prior_cases']['old/special'],old['case'])
        self.assertEqual(merged['counts']['exact_pairs'],4)
        row=merged['cases']['new/special']
        with self.assertRaises(ValueError):
            same_baseline(row,old['case'])
        with self.assertRaises(ValueError):
            validate_pass(row,old['manifest'],{'candidate':row['candidate']})
        with self.assertRaises(ValueError):
            validate_pass(old['case'],self.spec,old['registry']['special'])
        row['samples'][0]['numpy_chars']=1
        with self.assertRaisesRegex(ValueError,'digest versions'):
            same_baseline(old['case'],row)
        old['case']['samples'].pop()
        with self.assertRaises(ValueError):
            validate_pass(old['case'],old['manifest'],old['registry']['special'])

    def test_character_adapters(self):
        try:
            import numpy
        except ImportError:
            self.skipTest("NumPy not installed")
        self.run_suite("characters","characters")
        data=read(self.d/"characters/summary.json")
        self.assertEqual(data["counts"]["candidate_mismatch"],2)
        self.assertEqual(data["counts"]["paired_exact"],1)
        for row in data["cases"].values():
            self.assertTrue(all(s["numpy_chars"]==1 for s in row["samples"]))
        row=data["cases"]["characters/equal"]
        with self.assertRaisesRegex(ValueError,"digest versions"):
            same_baseline(read(FIX/"old.json")["case"],row)

    def test_scalar(self):
        try:
            import numpy as np
        except ImportError:
            self.skipTest('NumPy not installed')
        for a,b in ((np.str_(''),np.str_('\0')), (np.bytes_(b''),np.bytes_(b'\0'))):
            self.assertEqual(np.asarray(a).tobytes(),np.asarray(b).tobytes())
            self.assertNotEqual(digest(a),digest(b))
            self.assertNotEqual(digest([a]),digest([b]))
            self.assertNotEqual(digest(a),digest(np.asarray(a)))
            meta={'numpy_chars':0}
            digest({'a':[a,b]},meta)
            self.assertEqual(meta['numpy_chars'],2)


if __name__ == '__main__':
    unittest.main()

"""Integration tests for the FC command, packaged Skill and result boundaries."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile

from bioopt.fc_worker import digest

ROOT = Path(__file__).resolve().parents[1]

ADAPTER = """
import lib
CASES = {k:dict(features=['calc'],label=k,candidate='probe' if k in ('pair','bad') else '')
         for k in ['bad','error','skip','untraced','pair','ref']}
def run(case,variant,seed):
    if case=='skip':return {'status':'blocked','reason':'no provider'}
    if case=='untraced':return [seed]
    if case=='error':raise ValueError('upstream')
    value=lib.calc(seed,mode='actual')
    if case=='bad':return -0.0 if variant=='candidate' else 0.0
    return {'value':value, 'seed':seed}
"""


class FCTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.cmd = [sys.executable,'-m','bioopt','fc']
        self.lib = self.work/'src/lib/__init__.py'
        self.lib.parent.mkdir(parents=True)
        self.lib.write_text("def calc(x,mode): return 2*x\ndef gap(): pass\n")
        (self.work/'src/example.py').write_text("raise RuntimeError()\nlib.calc(2, mode='missing')\n")
        self.adapter = self.work/'adapter.py'
        self.adapter.write_text(ADAPTER)
        self.scan = ['scan','src','--package','lib','--out','inventory']
        self.run_spec = ['run','--adapter','adapter.py','--scan','inventory','--out','run','--no-monitor']

    def cli(self, args, status=0):
        p = subprocess.run(self.cmd+args,cwd=self.work,env={**os.environ,'PYTHONPATH':str(ROOT/'src')},
                           capture_output=True,text=True,timeout=30)
        self.assertEqual(p.returncode,status,(p.stdout,p.stderr))
        return json.loads(p.stdout) if status!=2 else p.stderr

    def test_coverage_and_failure_boundaries(self):
        self.assertEqual(self.cli(self.scan)['mentioned'],1)
        counts=self.cli(self.run_spec+['--strict'],1)
        self.assertEqual((counts['indexed'],counts['verified'],counts['in_paired_case']),(2,1,1))
        for v in ('baseline_error','blocked','mismatch','untraced','baseline_only'):
            self.assertEqual(counts['statuses'][v],1)
        report=['report','--scan','inventory','run','--out','combined.json']
        self.assertEqual(counts,self.cli(report))
        data=json.loads((self.work/'combined.json').read_text())
        self.assertEqual(len(data['gaps']),2)
        self.assertEqual([v['value'] for f in data['functions'].values() for v in f['unseen_arguments']],['missing'])
        pairs=data['cases']['run/pair']['pairs']
        self.assertEqual([x['order'][0] for x in pairs],['baseline','candidate']*2)
        self.assertEqual(len({x['seed'] for x in pairs}),2)
        self.assertEqual(self.cli(self.run_spec+['--resume']),counts)
        (self.work/'run/invalid.json').write_text('{}')
        self.assertIn('invalidate',self.cli(report,2))

    def test_filtered_resume_drift(self):
        self.cli(self.scan)
        args=self.run_spec+['--case','ref','--strict']
        self.assertEqual(self.cli(args)['pending'],5)
        self.assertIn('changed',self.cli(args+['--seed','9','--resume'],2))
        self.lib.write_text('def changed(): pass')
        self.assertIn('changed',self.cli(args+['--resume'],2))

    def test_skill_without_repo(self):
        with ZipFile(ROOT/'skills/fc.skill') as z:
            z.extractall(self.work)
        self.cmd=[sys.executable,'-I','fc/scripts/ao.py','fc']
        self.assertEqual(self.cli(self.scan)['functions'],2)
        self.assertEqual(self.cli(self.run_spec+['--case','ref'])['verified'],1)

    def test_output_fingerprints(self):
        values=[1,True,0.,-0.,'1',b'1',(1,),[1],{'1':1}]
        self.assertEqual(len(set(map(digest,values))),len(values))

    def test_plan_without_execution(self):
        self.lib.write_text("""raise RuntimeError('must not import')
if __name__ == '__main__':
    def script(): return 3
def gone(): return 1
def gone(a=2): return a
class Box:
    def __init__(self): self._x = 0
    @property
    def x(self): return self._x
    @x.setter
    def x(self, value): self._x = value
    @classmethod
    def create(cls): return cls()
    def _inner(self):
        def helper(n): return n+1
        return helper(3)
    def missing(self): raise NotImplementedError()
""")
        counts=self.cli(self.scan)
        self.assertEqual(counts['categories'],dict(earlier_definition=1,public_name=2,
                         special_method=1,property=2,internal=1,nested=1,stub=1,script_only=1))
        self.assertEqual(self.cli(['plan','--scan','inventory','--out','queue.json'])['verified'],0)
        data=json.loads((self.work/'queue.json').read_text())
        self.assertEqual(len(data['definitions']),10)
        self.assertTrue(any(r['parameters']=='a=2' and r['action']=='build_fixture'
                            for r in data['definitions']))

    def test_followup_matches_prior_and_retains_history(self):
        self.cli(self.scan)
        self.cli(self.run_spec+['--case','ref'])
        follow=self.run_spec.copy()
        follow[follow.index('run',1)]='follow'
        self.adapter.write_text(ADAPTER+"\nCASES={'ref': dict(CASES['ref'],candidate='ordered test')}\n")
        self.cli(follow)
        report=['report','--scan','inventory','run','--followup','follow','--out','joint.json']
        counts=self.cli(report)
        self.assertEqual([counts[k] for k in ('cases','paired_exact','exact_pairs','baseline_only')],[1,1,4,0])
        data=json.loads((self.work/'joint.json').read_text())
        self.assertEqual(data['replaced'],{'follow/ref':'run/ref'})
        self.assertEqual(data['prior_cases']['run/ref']['status'],'baseline_only')
        other=['report','--scan','inventory','run','--followup','follow','--out','extra.json']
        self.assertIn('unique baseline-only',self.cli(other+['--followup','follow'],2))
        p=self.work/'follow/cases/ref.json'
        record=json.loads(p.read_text())
        record['samples'][-1]['sha256']='a'*64
        p.write_text(json.dumps(record))
        self.assertIn('Inconsistent output digests',self.cli(other,2))
        for x in record['samples']:
            x['sha256']='a'*64
        p.write_text(json.dumps(record))
        self.assertIn('digests or seeds differ',self.cli(other,2))
        p.unlink()
        self.assertIn('must be complete',self.cli(other,2))

    def test_reject_different_followup_seeds_and_invalid_pair_records(self):
        self.cli(self.scan)
        self.cli(self.run_spec+['--case','ref'])
        self.adapter.write_text(ADAPTER+"\nCASES={'ref': dict(CASES['ref'],candidate='probe')}\n")
        self.cli(self.run_spec[:-2]+['new','--no-monitor','--seed','42'])
        args=['report','--scan','inventory','run','--followup','new','--out','joint.json']
        self.assertIn('digests or seeds differ',self.cli(args,2))
        p=self.work/'new/cases/ref.json'
        record=json.loads(p.read_text())
        record['pairs'][0]['ratio']=0
        p.write_text(json.dumps(record))
        self.assertIn('Inconsistent pair timings',self.cli(args,2))

    def test_attempts_are_separate_from_mismatches(self):
        self.cli(self.scan)
        counts=self.cli(self.run_spec)
        self.assertEqual([counts[k] for k in ('candidate_attempted','candidate_mismatch','paired_exact',
                                               'baseline_only','blocked','baseline_error','untraced')],
                          [2,1,1,1,1,1,1])
        queue=['plan','--scan','inventory','run','--out','plan.json']
        self.assertEqual(self.cli(queue),counts)
        data=json.loads((self.work/'plan.json').read_text())
        self.assertEqual(next(c['action'] for c in data['cases'] if c['case']=='run/bad'),
                         'reject_and_diagnose')

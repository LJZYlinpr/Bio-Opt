"""AO evidence contracts with synthetic Watch data and unpacked, offline Skills."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/ao/scripts"))
from diagnose import diagnose
from evaluate import evaluate, metrics, frontier, policy
from rank_candidates import rank
from retrieve import search, library


def span(name="total", start=0, end=10, ram=10):
    def metric(v):
        return dict(mean=v, integral=v*(end-start), covered_s=end-start, peak=v)
    axes = dict(cpu={"tracked_core_equivalents":metric(2)}, gpu={"uuid":{"gpu_pct":metric(3)}},
                vram={"uuid":{"tracked_vram_mib":metric(22)}},
                memory={"tracked_observed_pss_bytes":metric(ram*2**20)}, io={}, network={})
    return dict(name=name, start=start, end=end, duration_s=end-start, flags=[], axes=axes)


def sample_receipt():
    pairs = []
    for i in range(2):
        runs = {"baseline": dict(status=0, elapsed_seconds=10), "candidate": dict(status=0, elapsed_seconds=8),
                "validate":dict(status=0)}
        pairs.append(dict(warmup=False, order=["baseline","candidate"][::1-2*i], runs=runs))
    return dict(status="pass", candidate_id="test", warmups=0, repeats=2, pairs=pairs)


class AOTests(unittest.TestCase):
    def test_stage_overlap_and_resources(self):
        stages = [span("a",0,8,2),span("b",3,5,100),span("c",6,10,15)]
        result = diagnose(dict(schema="bioopt.watch.2",total=span(),stages=stages))
        self.assertEqual({r["name"]:r["exclusive_s"] for r in result["stages"]}, {"a":4,"b":0,"c":2})
        ops = {k:dict(stage=k,logic="l",flow="f",reason="r",change="c",test="t",invariants="i")
               for k in "abcd"}
        def plan(**kwargs):
            return rank(result, {"opportunities":ops}, [], 1, **kwargs)
        self.assertEqual(plan()["candidates"][0]["unit"],"a")
        self.assertEqual(plan(objective="pss_mib")["candidates"][0]["unit"],"b")
        self.assertEqual(plan()["needs_stage_binding"],["d"])
        self.assertTrue(all(x["next_action"]!="pilot" for x in plan(attempts=0)["candidates"]))
        previous = [plan()["candidates"][0]]
        self.assertEqual(plan(previous=previous)["candidates"][0]["unit"], "c")

    def test_no_device_or_network_guesses(self):
        w = span()
        self.assertEqual(metrics(w)["vram_mib"],22)
        w["flags"]=["shared_device","no_visible_tcp","partial_memory"]
        for k in ("gpu_board_busy_s", "vram_mib", "tcp_mib", "pss_mib"):
            self.assertNotIn(k,metrics(w))
        w["axes"]["cpu"]["tracked_core_equivalents"]["covered_s"]=1
        self.assertNotIn("cpu_core_s", metrics(w))
        with self.assertRaises(ValueError):
            diagnose(dict(schema="bioopt.watch.2",total=w,stages=[w,w]))

    def test_retrieval_keeps_counterexamples(self):
        results=search(library(), "NumPy random sampling order neighbors")
        self.assertIn("gold", [r["tier"] for r in results["leads"]])
        self.assertTrue(any("reject-type" in r["id"] for r in results["counterexamples"]))
        self.assertNotIn("failure",[r["tier"] for r in results["leads"]])
        self.assertIn("silver",results["available"])

    def test_gates(self):
        conf = dict(attempts=2)
        r=sample_receipt()
        self.assertEqual(evaluate(r,conf)["decision"],"defer")
        self.assertEqual(evaluate(r,dict(conf,caps=dict(vram_mib=128)))["decision"],"defer")
        self.assertEqual(evaluate(r,dict(conf,caps=dict(wall_s=7)))["decision"],"reject")
        r["pairs"][0]["runs"]["validate"]["status"]=1
        self.assertEqual(evaluate(r,conf)["decision"],"reject")
        self.assertEqual(evaluate(dict(r,status="validation_failed"),conf)["decision"],"reject")
        with self.assertRaises(ValueError):
            policy(dict(conf,objective="typo"))

    def test_result_requires_review(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"watch.json"
            path.write_text(json.dumps(dict(total=span())))
            r=sample_receipt()
            for pair in r["pairs"]:
                for arm in ("baseline","candidate"):
                    pair["runs"][arm]["resources"]=dict(status="complete",summary=str(path))
            result=evaluate(r,dict(attempts=1))
            self.assertEqual(result["decision"],"review")
            self.assertFalse(result["auto_accept"])
            self.assertIsNone(result["formal_tier"])
            r["pairs"][1]["runs"]["candidate"]["elapsed_seconds"]=11
            self.assertEqual(evaluate(r,dict(attempts=1))["reason"], "inconsistent_pairs")
            r["summary"]=dict(median_paired_speedup=.8)
            self.assertTrue(evaluate(dict(r,status="performance_failed"),dict(attempts=1))["studio"]["policy_triggered"])
            self.assertNotIn("studio",evaluate(dict(r,status="validation_failed"),dict(attempts=1)))

    def test_pareto_and_missing(self):
        rows=[dict(candidate=str(i),decision="review",costs={"wall_s":t,"pss_mib":m})
              for i,(t,m) in enumerate([(3,4),(2,5),(4,5),(3,3)])]
        rows.append(dict(candidate="unknown",decision="review",costs={"wall_s":1}))
        self.assertEqual(frontier(rows,policy(dict(attempts=5,pareto=["pss_mib"]))),["1","3"])

    def test_all_packages_standalone_and_source_drift(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            def run(file,*args, ok=True):
                cmd = [sys.executable,"-I",str(file),*map(str,args)]
                p=subprocess.run(cmd,cwd=root,text=True,capture_output=True)
                self.assertEqual(p.returncode==0,ok,p.stderr)
                return json.loads(p.stdout) if ok else p.stderr
            for name in ("ao","au","bioopt-auto-optimization","bioopt-source-audit"):
                with ZipFile(ROOT/"skills"/(name+".skill")) as z:
                    z.extractall(root)
                scripts=root/name/"scripts"
                if (scripts/"ao.py").exists():
                    self.assertIn("gold",run(scripts/"ao.py","retrieve","rng")["available"])
                    raw=root/(name+".jsonl")
                    raw.write_text(json.dumps({"time_utc":"2026-12-20T00:00:00+00:00"})+"\n")
                    self.assertEqual(run(scripts/"ao.py","engine","watch-report",raw)["frames"],1)
                src=root/(name+"-src")
                src.mkdir()
                (src/"a.py").write_text("def one(): return 1")
                ledger=root/(name+"-ledger")
                self.assertEqual(run(scripts/"audit.py","scan",src,ledger)["functions"],1)
                (src/"a.py").write_text("def one(): return 2")
                self.assertIn("changed",run(scripts/"audit.py","check",ledger,ok=False))

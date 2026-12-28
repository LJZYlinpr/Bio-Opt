"""Exercise the public CLI with a tiny disposable repository and private data root."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.work = self.root / "work"
        self.work.mkdir()
        self.private = self.root / "personal"
        (self.work / "run.py").write_text(
            "import sys, time, pathlib\n"
            "time.sleep(float(sys.argv[1]))\n"
            "pathlib.Path(sys.argv[2]).write_text('demo')\n")
        self.task = self.root / "task.json"

    def cli(self, *argv, ok=True):
        env = dict(os.environ, PYTHONPATH=str(ROOT/"src"), BIOOPT_MEMORY_DIR=str(self.private),
                   CUDA_VISIBLE_DEVICES="")
        p = subprocess.run([sys.executable, "-m", "bioopt", *argv], cwd=self.root, env=env,
                           capture_output=True, text=True, timeout=60)
        if ok is None:
            self.assertIn(p.returncode, (0, 2), (p.stdout, p.stderr))
            result = json.loads(p.stdout)
            self.assertEqual(p.returncode, {"review": 0, "defer": 2}[result["decision"]])
            return result
        self.assertEqual(p.returncode == 0, ok, (p.stdout, p.stderr))
        return json.loads(p.stdout) if ok else p

    def prepare(self, delay):
        result = self.cli("init", "--case", "demo", "--revision", "original", "--input", "run.py",
                          "--workdir", self.work, "--result", "test", "--out", self.task, "--repeats", "2",
                          "--", sys.executable, "run.py", str(delay), "{output}/test")
        self.assertFalse(result["executed"])

    def test_bad_baseline_stops(self):
        self.prepare(0)
        task = json.loads(self.task.read_text())
        task["validate"] = [sys.executable, "-c", "raise SystemExit(1)"]
        self.task.write_text(json.dumps(task))
        out = self.root / "check"
        self.cli("start", self.task, "--workdir", self.work, "--out", out, ok=False)
        self.assertEqual(json.loads((out/"handoff.json").read_text())["status"], "validation_failed")
        self.assertFalse((out/"au").exists())
        self.assertFalse(self.private.exists())

    def synthetic_trial(self, kind, candidate, policy, campaign):
        """Test only. Patch the runner in-process. No real measurement is reused or edited."""
        from types import SimpleNamespace
        from unittest.mock import patch
        with patch.object(sys, 'path', [str(ROOT/"src"), str(ROOT/"src"/"bioopt"/"optimizer"), *sys.path]):
            import archive
            from bioopt import benchmark
            from bioopt.watch_report import FIELDS
        original = benchmark.run_command
        def fixture(cmd, log, workdir, env, timeout, *, monitor):
            if not monitor:
                return original(cmd, log, workdir, env, timeout, monitor=False)
            self.assertIn(log.stem, {"baseline", "candidate"})
            Path(cmd[-1]).write_text("demo")
            elapsed = float(cmd[2])
            resources = {"status": "no_samples"}
            if kind == "complete" or (kind == "mixed" and log.stem == "baseline"):
                field = {"peak": None, "integral": None, "covered_s": 0}
                axes = {group: {key: field for key in FIELDS[group]}
                        for group in ("cpu", "memory", "io", "network")}
                axes.update(gpu={}, vram={})
                total = dict(duration_s=elapsed, flags=["gpu_query_missing"], axes=axes)
                summary = log.with_suffix(".synthetic.json")
                summary.write_text(json.dumps(dict(test_fixture=True, total=total, stages=[])))
                resources = {"status":"complete", "summary":str(summary)}
            return dict(test_fixture=True, peak_rss_kib=1024, status=0, elapsed_seconds=elapsed, resources=resources)
        args = SimpleNamespace(task=self.task, candidate=candidate, workdir=self.work,
                               policy=policy, campaign=campaign, change="PRIVATE shortcut",
                               hypothesis_id="eliminate")
        with patch.object(benchmark, "run_command", fixture):
            return archive.trial(args)

    def test_accept_and_prepare_separate_draft(self):
        self.check_workflow("complete")

    def test_no_samples_must_defer(self):
        self.check_workflow("missing")

    def test_inconsistent_observation_must_defer(self):
        self.check_workflow("mixed")

    def test_live_cli_never_accepts_missing_observation(self):
        self.check_workflow("live")

    def check_workflow(self, kind):
        self.prepare(1.2)
        if kind == "live":
            out = self.root / "check"
            result = self.cli("start", self.task, "--workdir", self.work, "--out", out)
            self.assertFalse(result["auto_accept"])
            for name in ("au", "retrieval.json", "baseline/receipt.json"):
                self.assertTrue((out/name).exists(), name)
            run = json.loads((out/"baseline/receipt.json").read_text())["pairs"][0]["runs"]["baseline"]
            expected = run["resources"].get("summary")
            self.assertEqual(result["watch"], expected)
            if expected:
                self.assertTrue((out/"diagnosis.json").exists())
                self.assertEqual(result["next"], "review_baseline_semantics_and_fill_au")
            else:
                self.assertFalse((out/"diagnosis.json").exists())
                self.assertEqual(result["watch_flags"], ["watch_unavailable"])
                self.assertEqual(result["next"], "collect_longer_watch_before_ranking")
        candidate = self.root / "candidate.json"
        candidate.write_text(json.dumps(dict(schema_version="1.0", case_id="demo",
                                            candidate_id="fast", revision="v2",
                                            candidate=[sys.executable, "run.py", "0.45", "{output}/test"])))
        policy = self.root / "policy.json"
        policy.write_text('{"attempts":1}')
        campaign = self.root / "study"
        if kind == "live":
            decision = self.cli("ao", "trial", "--task", self.task, "--candidate", candidate,
                                "--workdir", self.work, "--policy", policy, "--campaign", campaign,
                                "--change", "PRIVATE shortcut", "--hypothesis-id", "eliminate", ok=None)
        else:
            decision = self.synthetic_trial(kind, candidate, policy, campaign)
        attempt = campaign / "attempt-00001"
        accept = ["accept", attempt, "--condition", "PRIVATE only"]
        self.assertEqual(decision["status"], "pass")
        measured = json.loads((attempt / "measure/receipt.json").read_text())
        runs = [p["runs"][arm] for p in measured["pairs"] if not p["warmup"]
                for arm in ("baseline", "candidate")]
        missing = any(r["resources"].get("status") != "complete"
                      or not r["resources"].get("summary") for r in runs)
        incomplete = any("incomplete_window" in r["resources"].get("flags", []) for r in runs)
        if kind == "complete":
            self.assertFalse(missing)
        elif kind in ("missing", "mixed"):
            self.assertTrue(missing)
        if missing or incomplete:
            self.assertEqual(decision["decision"], "defer")
            if kind == "missing":
                self.assertEqual(decision["reason"], "check_unobserved_contention")
            elif kind == "mixed":
                self.assertEqual(decision["reason"], "device_mismatch_or_shared")
            else:
                self.assertIn(decision["reason"], ("check_unobserved_contention", "device_mismatch_or_shared"))
            self.cli(*accept, "--confirm", ok=False)
            self.assertFalse(self.private.exists())
            return
        self.assertEqual(decision["decision"], "review")
        self.cli(*accept, ok=False)
        self.assertFalse(self.private.exists())
        receipt = attempt/"measure/receipt.json"
        original = receipt.read_bytes()
        receipt.write_bytes(original+b" ")
        self.cli(*accept, "--confirm", ok=False)
        self.assertFalse(self.private.exists())
        receipt.write_bytes(original)
        entry = self.cli(*accept, "--confirm")
        self.assertFalse(entry["published"])
        self.assertEqual(Path(entry["stored"]).stat().st_mode & 0o777, 0o600)
        self.assertIsNone(self.cli("memory")[0]["formal_tier"])
        prior = self.cli("ao", "retrieve", "shortcut")
        self.assertTrue(any(r["tier"] == "personal" for r in prior["leads"]))
        fields = ("method submitter topic workload scope contract signal change condition "
                  "baseline_revision candidate_revision model harness config_revision budget human_intervention")
        public = self.root / "public.json"
        public.write_text(json.dumps({k:"public" for k in fields.split()}))
        draft = self.cli("contribute", entry["id"], "--public", public, "--out", self.root/"drafts")
        self.assertFalse(draft["published"])
        folder = Path(draft["draft"])
        self.assertEqual(json.loads((folder/"trajectory.json").read_text())["review"]["status"], "pending")
        for f in folder.iterdir():
            self.assertNotIn("PRIVATE", f.read_text())
            self.assertNotIn(str(self.work), f.read_text())

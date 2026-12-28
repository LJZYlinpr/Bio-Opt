"""Storage relationships are optional, explicit and limited to observed arrays."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT / "skills/fc/examples/alias"
GOOD = (HERE / "positive.py").read_text(encoding="utf-8")
BAD = (HERE / "negative.py").read_text(encoding="utf-8")


@unittest.skipUnless(importlib.util.find_spec("numpy"), "NumPy examples")
class AliasTests(unittest.TestCase):
    def check(self, src, reason=None):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "adapter.py"
            path.write_text(src, encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, "-B", "-m", "bioopt", "fc", "compose",
                 "--adapter", str(path), "--seed", "17", "--seed", "23",
                 "--out", "result", "--timeout", "15"],
                cwd=work, env=dict(os.environ, PYTHONPATH=str(ROOT / "src")),
                capture_output=True, text=True, timeout=45)
            self.assertEqual(proc.returncode, int(bool(reason)), (proc.stdout, proc.stderr))
            data = json.loads((Path(work) / "result/compose.json").read_text())
            if reason:
                self.assertEqual(data["first_difference"]["reason"], reason)
            else:
                self.assertEqual(data["status"], "verified_for_cases")
            return data

    def test_explicit_contract(self):
        success = self.check(GOOD)
        self.assertEqual(success["alias_contract"]["version"], 2)
        self.assertEqual(success["alias_contract"]["history_depth"], 2)
        self.assertEqual(len(success["workers"]), 2)
        change = self.check(BAD, "alias_relation")["first_difference"]
        self.assertEqual(change["path"], ["final", "normalized"])
        self.assertEqual(change["other"], ["before", "sample"])
        self.assertEqual(change["actual"], [False, True, True, True, True])

    def test_disabled_keeps_legacy_scope(self):
        old = BAD.replace("ALIAS_HISTORY = 2", "").replace("ALIAS_PATHS =", "NOT_CHECKED =")
        self.assertNotIn("alias_contract", self.check(old))

    def test_missing_or_too_many_fields(self):
        self.check(GOOD + "\nALIAS_PATHS = {}\n", "alias_contract")
        self.check(GOOD + '\nALIAS_PATHS["final"] = [("unknown",)]\n',
                   "alias_path_missing")
        self.check(GOOD + '\nALIAS_PATHS["final"] = [(str(i),) for i in range(15)]\n',
                   "alias_limit")

    def test_stable_projection_required(self):
        self.check(GOOD.replace('return {"sample": x}', 'return {"sample": x.view()}'),
                   "alias_input_projection_changed")

    def test_external_storage_unverified(self):
        self.check(GOOD.replace("return np.arange(seed, seed + 8, dtype=\"f8\")",
                                "return np.frombuffer(bytearray(64), dtype=\"f8\")"),
                   "alias_owner_unknown")

    def test_native_history_shared(self):
        old = GOOD + "\nprepare = __import__('functools').lru_cache(2)(prepare)\n"
        self.check(old, "alias_native_history_shared")

    def test_depth_choice_is_visible(self):
        single = GOOD.replace("ALIAS_HISTORY = 2", "")
        self.assertEqual(self.check(single)["alias_contract"]["history_depth"], 1)
        self.check(single + "\nALIAS_HISTORY = True\n", "alias_history_invalid")
        self.check(single + "\nALIAS_HISTORY = 3\n", "alias_history_invalid")

    def test_reuse_after_two_requests(self):
        source = GOOD.replace("def run(", "pending = []\n\ndef run(")
        source = source.replace("    if fail:",
                                "    if len(pending) == 2:\n"
                                "        pending.pop(0)[0] = 0\n"
                                "    pending.append(normalized)\n"
                                "    if fail:")
        self.check(source.replace("ALIAS_HISTORY = 2", "ALIAS_HISTORY = 1"))
        diff = self.check(source, "alias_retained_value")["first_difference"]
        self.assertEqual(diff["age"], 2)

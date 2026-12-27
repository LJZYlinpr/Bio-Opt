"""Exercise the standalone Skill the way an installed agent would."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "skills/bioopt-source-audit/scripts/audit.py"


class AuditTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "source"
        self.root.mkdir()
        self.out = self.root.parent / "audit"

    def invoke(self, *args, ok=True):
        result = subprocess.run([sys.executable, str(SCRIPT), *args], text=True, capture_output=True)
        self.assertEqual(result.returncode == 0, ok, result.stdout + result.stderr)
        return result

    def scan(self):
        self.invoke("scan", self.root, self.out)
        return json.loads((self.out / "inventory.json").read_text())

    def test_cross_file_and_lexical_edges(self):
        pkg = self.root / "src/pkg"
        pkg.mkdir(parents=True)
        (pkg / "__init__.py").write_text("")
        (pkg / "a.py").write_text("def f(x): return x\n")
        (pkg / "b.py").write_text("""from .a import f as run
raise RuntimeError("source must not execute")
class M:
    def loss(self): return run(1)
    async def train(self):
        def inner(): return self.loss()
        return [inner() for _ in range(4)]
def shadow(run): return run()
def unknown(obj): return obj.loss()
a, b = lambda: 1, lambda: 2
""")
        units = self.scan()["units"]
        rows = {u["name"]: u for u in units.values()}
        self.assertEqual(sum(u["kind"] == "lambda" for u in units.values()), 2)
        self.assertEqual(rows["M.train"]["kind"], "async")
        self.assertEqual(rows["M.train"]["calls"][0]["loop"], 1)
        self.assertEqual(len(rows["M.loss"]["callers"]), 1)
        self.assertEqual(len(rows["f"]["callers"]), 1)
        self.assertTrue(rows["M.train.inner"]["calls"][0]["target"].endswith(":M.loss"))
        self.assertNotIn("target", rows["unknown"]["calls"][0])
        self.assertNotIn("target", rows["shadow"]["calls"][0])

    def test_constructor_alias_and_reassignment(self):
        (self.root / "model.py").write_text("class Model:\n    def fit(self): pass\n")
        (self.root / "entry.py").write_text("""from model import Model as M
def once():
    a = M()
    a.fit()
def ambiguous(flag):
    a = M()
    if flag: a = other()
    a.fit()
""")
        rows = {u["name"]: u for u in self.scan()["units"].values()}
        self.assertTrue(rows["once"]["calls"][-1]["target"].endswith(":Model.fit"))
        self.assertNotIn("target", rows["ambiguous"]["calls"][-1])

    def test_unparsed_and_external_files_are_visible(self):
        (self.root / "bad.py").write_text("def broken(")
        (self.root / "native.cu").write_text("void foo() {}")
        (self.root / "link.py").symlink_to(SCRIPT)
        (self.root / "entry").write_text("#!/usr/bin/env python3\npass\n")
        files = self.scan()["files"]
        self.assertEqual(files["bad.py"]["status"], "error")
        self.assertEqual(files["link.py"]["status"], "symlink")
        self.assertEqual(files["native.cu"]["status"], "manual")
        self.assertEqual(files["entry"]["status"], "indexed")
        self.assertEqual(len(json.loads(self.invoke("check", self.out, ok=False).stdout)["manual_or_error"]), 3)

    def test_review_integrity_and_staleness(self):
        src = self.root / "demo.ipynb"
        src.write_text(json.dumps({"cells": [{"cell_type": "code", "source": ["!cmd\n", "def f(): pass"]}]}))
        self.invoke("scan", self.root, self.root / "run", ok=False)
        self.scan()
        path = self.out / "reviews.json"
        reviews = json.loads(path.read_text())
        self.assertEqual(len(reviews), 2)
        for item in reviews.values():
            item.update(logic="reads X", flow="entry", decision="keep", reason="required")
        module, function = reviews.values()
        function["decision"] = "candidate"
        path.write_text(json.dumps(reviews))
        self.assertEqual(json.loads(self.invoke("check", self.out, ok=False).stdout)["pending"], 2)
        function.update(change="reuse", invariants="order", test="compare bytes")
        module["manual_lines_review"] = "shell directive inspected"
        path.write_text(json.dumps(reviews))
        self.invoke("scan", self.root, self.out, ok=False)
        self.invoke("check", self.out)
        path.write_text("{}")
        self.assertIn("IDs differ", self.invoke("check", self.out, ok=False).stderr)
        path.write_text(json.dumps(reviews))
        src.write_text(src.read_text() + "\n")
        self.assertIn("changed", self.invoke("check", self.out, ok=False).stderr)

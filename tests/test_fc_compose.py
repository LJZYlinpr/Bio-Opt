"""Contract/regression tests for the optional FC composition checker."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
DEMO = (ROOT / "examples/compose/adapter.py").read_text()


class ComposeTests(unittest.TestCase):
    def call(self, src=DEMO, args=(), expected=1):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        folder = Path(temp.name)
        adapter = folder / "adapter.py"
        adapter.write_text(src)
        dest = folder / "report"
        cmd = [sys.executable, "-m", "bioopt", "fc", "compose", "--out", str(dest),
               "--adapter", str(adapter), "--timeout", "15", *args]
        p = subprocess.run(cmd, cwd=folder, capture_output=True, text=True, timeout=50,
                           env=dict(os.environ, PYTHONPATH=str(ROOT / "src")))
        self.assertEqual(p.returncode, expected, (p.stdout, p.stderr))
        self.assertFalse((folder / "touch").exists())
        if expected != 2:
            return json.loads((dest / "compose.json").read_text())

    def reason(self, src, expected):
        report = self.call(src)
        self.assertNotEqual(report["status"], "verified_for_cases")
        self.assertEqual(report["first_difference"]["reason"], expected)
        return report["first_difference"]

    def test_repeated_interleaving_and_recovery(self):
        r = self.call(DEMO + "\nopen('touch','a').close()\n", expected=0)
        self.assertEqual(r["status"], "verified_for_cases")
        self.assertEqual(len(r["workers"]), 2)
        for w in r["workers"]:
            rows = w["rows"]
            self.assertEqual(len(rows), 42)
            self.assertEqual({x["arm"] for x in rows if x["fault"]}, {"O", "A", "B", "A+B"})
            self.assertTrue(all(rows[i+1]["arm"] == "O" for i, x in enumerate(rows) if x["fault"]))
            self.assertTrue(all(x["passed"] and x["inputs"] and x["state"] for x in rows))

    def test_missed_by_validator_only_together(self):
        src = DEMO.replace("if fail is not None:", "if arm=='A+B': total+=1\n    if fail is not None:")
        difference = self.reason(src + "\ndef validate(*args):return True\n", "value")
        self.assertEqual(difference["path"], ["final", "total"])

    def test_intermediate_order_and_types(self):
        for change, kind in [("values.reverse()", "value"), ("values=tuple(values)", "type_or_shape"),
                             ("values[0]=float(values[0])", "type_or_shape")]:
            with self.subTest(change=change):
                src = DEMO.replace("if fail is not None:", "if arm=='A+B': "+change+"\n    if fail is not None:")
                self.assertEqual(self.reason(src, kind)["path"][0], "intermediate")

    def test_lost_side_effect(self):
        self.reason(DEMO.replace("    return dict(intermediate=", "    if arm=='A':case.append(0)\n    return dict(intermediate="), "length")

    def test_no_hit_or_observation(self):
        self.reason(DEMO.replace('hit("B", "fast")', 'hit("B","baseline")'), "branch_miss")
        self.reason(DEMO.replace('return {"rng": random.getstate()}', 'return {}'), "unobserved_fields")
        self.reason(DEMO.replace('return {"rng": random.getstate()}', 'return {"rng": None}'), "empty_field")
        self.reason(DEMO.replace("    return result[", "    return False and result["), "validator_rejected")

    def test_exception_path_and_rng_pollution(self):
        self.reason(DEMO.replace("        fail()", "        if arm=='A+B':random.random()\n        fail()"), "value")
        self.reason(DEMO.replace("        fail()", "        pass"), "fault_not_propagated")
        self.reason(DEMO.replace("        fail()", "        if arm=='A+B':case.reverse()\n        fail()"), "value")

    def test_inputs_and_seed_coverage(self):
        self.reason(DEMO.replace("random.Random(seed)", "random.Random(1)"), "seed_inputs_identical")
        self.reason(DEMO.replace("random.Random(seed)", "random.Random(seed+counter())")+
                    "\nimport itertools\ncounter=itertools.count().__next__\n", "value")
        self.call(args=["--seed","1","--seed","1"], expected=2)

    def test_intermittent_contamination_detected_after_combo(self):
        more = """
polluted = False
impl = run
def run(case, arm, hit, fail):
    global polluted
    result = impl(case, arm, hit, fail)
    if polluted and arm == "O":
        result["final"]["total"] += 1
    polluted = arm == "A+B"
    return result
"""
        self.reason(DEMO+more, "value")

    def test_worker_exit(self):
        self.reason("import os\nos._exit(0)\n", "worker_exit")

    @unittest.skipUnless(importlib.util.find_spec("numpy"), "optional array checks")
    def test_ndarray_physical_contract(self):
        src = DEMO + """
import numpy as np
original = run
def run(case, arm, hit, fail):
    result = original(case, arm, hit, fail)
    owner = np.arange(6, dtype=np.float64)
    arr = owner[:]
    if arm == 'A+B':
        CHANGE
    assert arr.tobytes() == owner.tobytes()
    result['intermediate']['values'] = arr
    return result
"""
        cases = {
            "negative_stride": """arr = owner[::-1].copy()[::-1]
        assert arr.strides == (-8,)
        try:
            np.frombuffer(arr)
        except (BufferError, ValueError):
            pass
        else:
            raise AssertionError("expected incompatible buffer")""",
            "readonly": "arr.flags.writeable = False",
            "ownership": "arr = owner",
            "f_order": "arr = np.asfortranarray(owner.reshape(2,3))[:]",
        }
        for name, change in cases.items():
            with self.subTest(name=name):
                code = src.replace("CHANGE", change)
                if name == "f_order":
                    code = code.replace("arr = owner[:]", "arr = owner.reshape(2,3)")
                discrepancy = self.reason(code, "ndarray_contract")
                self.assertEqual(discrepancy["path"], ["intermediate", "values"])

    @unittest.skipUnless(importlib.util.find_spec("numpy"), "optional array checks")
    def test_explicit_alias_check(self):
        src = DEMO + """
import numpy as np
original = run
FIELDS["effects"].append("aliases")
def fault_effects(case):
    return {"input_after":case, "aliases":True}
def run(case, arm, hit, fail):
    result = original(case, arm, hit, fail)
    owner = np.arange(3)
    a, b = owner[:], (owner.copy() if arm == 'A+B' else owner)[:]
    result["intermediate"]["values"] = [a, b]
    result["effects"]["aliases"] = np.shares_memory(a,b)
    return result
"""
        self.assertEqual(self.reason(src, "value")["path"], ["effects", "aliases"])

    def test_input_projection_after_call_and_validator(self):
        src = DEMO + """
impl = run
def run(case, arm, hit, fail):
    if fail and arm == 'A+B':
        FAULT
    out = impl(case, arm, hit, fail)
    out['effects']['input_after'] = list(case)
    if arm == 'A+B':
        NORMAL
    return out
def validate(case, result):
    VALIDATE
    return True
"""
        for site, path in [('NORMAL', 'inputs_after_run'), ('FAULT', 'inputs_after_fault'),
                           ('VALIDATE', 'validator_input_mutation')]:
            code = src
            for name in ('NORMAL', 'FAULT', 'VALIDATE'):
                code = code.replace(name, 'case[0] += 1' if site == name else 'pass')
            self.assertEqual(self.reason(code, 'value')['path'][0], path)

    def test_native_in_place_and_exception_updates(self):
        code = DEMO.replace("        fail()", "        case[0] += 7\n        fail()").replace(
            "    return dict(intermediate=", "    case.reverse()\n    return dict(intermediate=")
        report = self.call(code, expected=0)
        self.assertEqual(report["schema"], "bioopt-fc-compose-2")
        for worker in report["workers"]:
            self.assertTrue(all(row["previous_checked"] for row in worker["rows"][1:]))
            self.assertTrue(any(row["inputs_after"] != row["inputs"] for row in worker["rows"]))

    def test_previous_observations(self):
        src = DEMO + """
impl = run
prior = None
def run(case, arm, hit, fail):
    global prior
    if prior is not None:
        prior[0] += 1
    if fail:
        prior = case
    out = impl(case, arm, hit, fail)
    prior = REFERENCE
    return out
"""
        for ref, path in [("case","previous_input"), ("out['intermediate']['values']", "previous_result")]:
            self.assertEqual(self.reason(src.replace("REFERENCE", ref), "value")["path"][0], path)

    def test_empty_nested_and_real_zero_hits(self):
        src = DEMO + """
impl = run
def run(case, arm, hit, fail):
    out = impl(case, arm, hit, fail)
    out['final']['total'] = FILTER
    return out
def validate(case, result):
    return result['final']['total'] == [x for x in case if x == 37]
"""
        self.reason(src.replace("FILTER", "{'hits':[(),None,{}]}") +
                    "\ndef validate(*args):return True\n", "empty_field")
        self.call(src.replace("FILTER", "[x for x in case if x == 37]"), expected=0)

    @unittest.skipUnless(importlib.util.find_spec("numpy"), "optional array checks")
    def test_empty_arrays_and_numpy_scalar_dtype(self):
        src = DEMO + """
import numpy as np
impl = run
def run(case, arm, hit, fail):
    out = impl(case, arm, hit, fail)
    out['final']['total'] = CHANGE
    return out
def validate(*args):return True
"""
        self.reason(src.replace("CHANGE", "np.empty((2,0))"), "empty_field")
        for make, nul in [("np.str_", "chr(0)"), ("np.bytes_", "bytes([0])")]:
            expr = make + "(" + nul + " if 'B' in arm else '')"
            self.reason(src.replace("CHANGE", expr), "type_or_shape")
        for empty in ["''", "b''", "np.str_('')", "np.bytes_(b'')"]:
            self.reason(src.replace("CHANGE", empty), "empty_field")
        self.call(src.replace("CHANGE", "np.str_(chr(0))"), expected=0)

"""Exercise the exact comparison and evaluation sandbox."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from bioopt.studio.sandbox import evaluation_command
from bioopt.studio.verify import compare, output_paths


class GateTests(unittest.TestCase):
    def test_exact_files_and_symbolic_links(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            before, after = root / "before", root / "after"
            before.mkdir()
            after.mkdir()
            (before / "result").write_text("reference\n", encoding="utf-8")
            (after / "result").write_text("reference\n", encoding="utf-8")
            self.assertTrue(compare(before, after, ["result"])["pass"])
            (after / "result").write_text("different\n", encoding="utf-8")
            self.assertFalse(compare(before, after, ["result"])["pass"])
            (after / "result").unlink()
            (after / "result").symlink_to(before / "result")
            self.assertFalse(compare(before, after, ["result"])["pass"])
            with self.assertRaises(ValueError):
                output_paths(["../result"])

    @unittest.skipUnless(shutil.which("bwrap"), "bubblewrap required")
    def test_benchmark_sandbox_exposes_only_its_output_for_writes(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            output, sibling = root / "output", root / "sibling"
            output.mkdir()
            sibling.mkdir()
            (sibling / "reference").write_text("fixture", encoding="utf-8")
            script = """
from pathlib import Path
from tempfile import TemporaryFile
assert not Path('sibling/reference').exists()
with TemporaryFile(): pass
try:
    Path('task-manifest').write_text('forbidden')
except OSError:
    pass
else:
    raise AssertionError('evaluation inputs must be read-only')
Path('output/result').write_text('measured')
"""
            command = evaluation_command([sys.executable, "-c", script], output=output,
                                         protected=(sibling,), cwd=root)
            subprocess.run(command, check=True, timeout=15)
            self.assertEqual((output / "result").read_text(), "measured")

"""Exercise the local HTTP and exact comparison boundaries without a provider call."""
import http.client
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest

from bioopt.studio.sandbox import evaluation_command
from bioopt.studio.server import StudioServer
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


class StubController:
    def list(self):
        return []


class LocalApiTests(unittest.TestCase):
    def test_health_login_and_origin(self):
        token = "fixture-token-abcdef1234567890123456"
        with StudioServer(0, StubController(), {}, token) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
            try:
                def request(method, path, body=None, **headers):
                    payload = None if body is None else json.dumps(body)
                    if payload is not None:
                        headers["Content-Type"] = "application/json"
                    connection.request(method, path, payload, headers)
                    response = connection.getresponse()
                    return response.status, response.read(), response.getheader("Set-Cookie")

                self.assertEqual(request("GET", "/api/health")[0], 200)
                self.assertEqual(request("GET", "/api/quests")[0], 401)
                self.assertEqual(request("POST", "/api/login", {"token": token}, Origin="https://example.com")[0], 403)
                status, _, cookie = request("POST", "/api/login", {"token": token})
                self.assertEqual(status, 200)
                self.assertIn("HttpOnly", cookie)
                self.assertEqual(json.loads(request("GET", "/api/quests", Cookie=cookie.split(";", 1)[0])[1]), [])
                self.assertEqual(request("GET", "/", Host="example.com")[0], 421)
                self.assertIn(b"BioOpt", request("GET", "/")[1])
            finally:
                connection.close()
                server.shutdown()
                thread.join(timeout=5)

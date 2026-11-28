"""Exercise real Git deployment with a synthetic implementation of the Codex CLI."""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from bioopt.studio.runner import Runner
from bioopt.studio.controller import Controller


FAKE_CODEX = '''
import json
from pathlib import Path
import sys

argv = sys.argv[1:]
get = lambda option: argv[argv.index(option) + 1]
output = Path(get('--output-last-message'))
source = Path(get('--cd'))
prompt = sys.stdin.read()
assert prompt.strip()
assert (source / 'README.md').is_file()
if get('--sandbox') == 'read-only':
    response = {
        'interpreter': '{venv}/bin/python', 'workdir': '.',
        'setup_argv': [['uv', 'venv', '--python', '{host_python}', '{venv}']],
        'run': ['{python}', '{source}/lowercase.py', '{data}', '{output}'],
        'outputs': ['result.txt'], 'claim_scope': 'Text fixture only',
        'timing_scope': 'Command including read and write',
        'equivalence_contract': 'Identical text result', 'data_path': 'demo.txt',
    }
else:
    path = source / 'lowercase.py'
    path.write_text(path.read_text().replace('time.sleep(0.25)', 'time.sleep(0.01)'))
    response = {'hypothesis': 'Remove simulated overhead.', 'changed': True}
output.write_text(json.dumps(response), encoding='utf-8')
'''


def wait_for(controller, quest, status):
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        snapshot = controller.get(quest)
        if snapshot['status'] == status:
            return snapshot
        if snapshot['status'] == 'failed':
            raise AssertionError(snapshot.get('error'))
        time.sleep(0.03)
    raise AssertionError(f'quest did not reach {status}')


@unittest.skipUnless(all(shutil.which(tool) for tool in ("git", "uv", "bwrap")), "git, uv and bubblewrap required")
class RunnerTests(unittest.TestCase):
    def test_documented_repo_example_and_isolated_candidate(self):
        with tempfile.TemporaryDirectory(prefix="bioopt-runner-fixture-") as scratch:
            root = Path(scratch)
            repository = root / "upstream"
            repository.mkdir()
            (repository / "README.md").write_text("# Example\nRun lowercase.py on demo.txt.\n")
            (repository / "demo.txt").write_text("A Small Example\n")
            original = (
                "from pathlib import Path\nimport sys, time\ntime.sleep(0.25)\n"
                "text = Path(sys.argv[1]).read_text()\n"
                "Path(sys.argv[2], 'result.txt').write_text(text.lower())\n"
            )
            (repository / "lowercase.py").write_text(original)
            subprocess.run(["git", "init", "-q", str(repository)], check=True)
            git = ["git", "-C", str(repository)]
            subprocess.run([*git, "add", "."], check=True)
            subprocess.run([*git, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.net",
                            "commit", "-qm", "Documented test fixture"], check=True)
            revision = subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip()
            codex = root / "fake-codex"
            codex.write_text(f"#!{sys.executable}\n{FAKE_CODEX}")
            codex.chmod(0o700)
            runner = Runner(codex=str(codex))
            runtime = root / "workspace"
            controller = Controller(runtime, runner)
            quest = controller.create({"repository": "https://github.com/example/lowercase",
                                       "rounds": 1, "repeats": 2, "min_speedup": 1.1})['id']
            try:
                with patch.dict(os.environ, {
                    "GIT_CONFIG_COUNT": "1",
                    "GIT_CONFIG_KEY_0": f"url.{repository.as_uri()}.insteadOf",
                    "GIT_CONFIG_VALUE_0": "https://github.com/example/lowercase.git",
                }):
                    controller.action(quest, "deploy")
                    deployment = wait_for(controller, quest, "deployed")["deployment"]
                controller.action(quest, "start")
                state = wait_for(controller, quest, "completed")
            finally:
                controller.close()
            self.assertEqual(deployment["revision"], revision)
            self.assertEqual(Path(deployment["data"]).read_text(), "A Small Example\n")
            self.assertTrue(deployment["input_sha256"])
            prefix = subprocess.check_output([deployment["interpreter"], "-c", "import sys; print(sys.prefix)"],
                                             text=True).strip()
            self.assertEqual(Path(prefix), Path(deployment["interpreter"]).parent.parent)
            attempt = state["rounds"][0]["attempts"][0]
            self.assertEqual(attempt["status"], "promoted", attempt)
            self.assertGreaterEqual(attempt["receipt"]["summary"]["median_paired_speedup"], 1.1)
            deployed = Path(deployment["source"]) / "lowercase.py"
            proposed = Path(state["incumbent"]["source"]) / "lowercase.py"
            self.assertEqual(deployed.read_text(), original)
            self.assertIn("time.sleep(0.01)", proposed.read_text())

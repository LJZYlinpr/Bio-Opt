"""Exercise the durable controller with a nonscientific fixture and no model calls."""
from hashlib import sha256
from pathlib import Path
import shutil
import sys
import tempfile
import time
import unittest

from bioopt.studio.controller import Controller
from bioopt.studio.store import read_json, write_json


WORKLOAD = """from pathlib import Path
import sys
import time

# This toy algorithm doubles an integer from the supplied file.
time.sleep(DELAY)
value = int(Path(sys.argv[1]).read_text(encoding='utf-8'))
Path(sys.argv[2], 'result.txt').write_text(str(value * 2 + ERROR), encoding='utf-8')
"""


class FixtureRunner:
    def __init__(self):
        self.proposals = []

    @staticmethod
    def _implementation(source, delay, error):
        workdir = source / "example"
        workdir.mkdir(parents=True)
        script = WORKLOAD.replace("DELAY", repr(delay)).replace("ERROR", repr(error))
        (workdir / "run.py").write_text(script, encoding="utf-8")
        return workdir

    def prepare(self, quest, config, log):
        source = quest / "original"
        workdir = self._implementation(source, 0.28, 0)
        data = quest / "data.txt"
        data.write_text("13", encoding="utf-8")
        log.write_text("Deployed the synthetic integer fixture.\n", encoding="utf-8")
        return {
            "source": str(source), "workdir": str(workdir), "revision": "original",
            "interpreter": sys.executable, "data": str(data),
            # Intentionally use a relative entry point to exercise per-candidate cwd.
            "run": ["{python}", "run.py", "{data}", "{output}"],
            "outputs": ["result.txt"], "claim_scope": "Synthetic integer fixture",
            "equivalence_contract": "Exact output bytes", "threads": 1,
            "input_sha256": {"data.txt": sha256(data.read_bytes()).hexdigest()},
        }

    def propose(self, quest, deployment, incumbent, history, attempt, log):
        self.proposals.append((incumbent["revision"], history))
        number = len(self.proposals)
        source = attempt / "source"
        self._implementation(source, 0.01, 1 if number == 2 else 0)
        patch = attempt / "patch.diff"
        patch.write_text(f"Synthetic attempt {number}\n", encoding="utf-8")
        log.write_text(f"Finished fixture proposal {number}.\n", encoding="utf-8")
        return {
            "source": str(source), "revision": f"candidate-{number}",
            "hypothesis": f"Synthetic hypothesis {number}", "changed": number != 3,
            "patch": str(patch),
        }


def wait_for(controller, quest, *states):
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        snapshot = controller.get(quest)
        if snapshot["status"] in states or snapshot["status"] == "failed":
            return snapshot
        time.sleep(0.03)
    raise AssertionError(f"quest did not reach {states}: {controller.get(quest)}")


@unittest.skipUnless(shutil.which("bwrap"), "bubblewrap required")
class QuestTests(unittest.TestCase):
    def test_three_rounds_and_persisted_resume(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            runner = FixtureRunner()
            controller = Controller(root, runner)
            quest = controller.create({"repository": "https://github.com/example/integers",
                                       "rounds": 3, "repeats": 2, "min_speedup": 1.10})["id"]
            try:
                self.assertEqual(controller.get(quest)["status"], "created")
                self.assertEqual(runner.proposals, [])
                controller.action(quest, "deploy")
                deployed = wait_for(controller, quest, "deployed")
                self.assertEqual(deployed["status"], "deployed", deployed.get("error"))
                controller.action(quest, "start")
                result = wait_for(controller, quest, "completed")
                self.assertEqual(result["status"], "completed", result.get("error"))
            finally:
                controller.close()

            self.assertEqual(result["baseline_qualification"]["status"], "pass")
            self.assertEqual([row["status"] for row in result["rounds"]],
                             ["promoted", "rejected", "no_change"], result["rounds"])
            self.assertEqual(result["incumbent"]["revision"], "candidate-1")
            self.assertEqual([revision for revision, _ in runner.proposals],
                             ["original", "candidate-1", "candidate-1"])
            self.assertTrue(all(history for _, history in runner.proposals))
            workspace = root / "quests" / quest
            first = result["rounds"][0]["attempts"][0]
            receipt_path = workspace / first["result_dir"] / "receipt.json"
            receipt = read_json(receipt_path)
            self.assertEqual(receipt["status"], "pass")
            self.assertGreaterEqual(receipt["summary"]["median_paired_speedup"], 1.1)
            self.assertEqual(receipt["input_sha256"], deployed["deployment"]["input_sha256"])
            second = result["rounds"][1]["attempts"][0]
            self.assertEqual(read_json(workspace / second["result_dir"] / "receipt.json")["status"],
                             "validation_failed")

            # Seed an interrupted third attempt as if a prior process had stopped mid-round.
            old_receipt = receipt_path.read_bytes()
            result["status"] = "running"
            result["active_round"] = "round:3"
            result["rounds"][2]["status"] = "running"
            result["rounds"][2]["attempts"][0]["status"] = "running"
            write_json(workspace / "quest.json", result)
            resumed_runner = FixtureRunner()
            resumed_runner.proposals = list(runner.proposals[:2])
            resumed = Controller(root, resumed_runner)
            try:
                interrupted = resumed.get(quest)
                self.assertEqual(interrupted["status"], "interrupted")
                self.assertEqual(len(resumed_runner.proposals), 2)
                resumed.action(quest, "resume")
                completed = wait_for(resumed, quest, "completed")
                self.assertEqual(completed["status"], "completed")
                attempts = completed["rounds"][2]["attempts"]
                self.assertEqual([attempt["status"] for attempt in attempts], ["interrupted", "no_change"])
                self.assertNotEqual(attempts[0]["attempt_id"], attempts[1]["attempt_id"])
                self.assertEqual(receipt_path.read_bytes(), old_receipt)
                self.assertIn("recovered_interrupted", (workspace / "events.jsonl").read_text())
            finally:
                resumed.close()

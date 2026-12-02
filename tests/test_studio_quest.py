"""Exercise the durable controller with a nonscientific fixture and no model calls."""
from hashlib import sha256
import os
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
        self.goal_context = []
        self.plans = []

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

    def plan_goal(self, quest, deployment, incumbent, goal, history, attempt, log):
        self.plans.append((goal, deployment.get("goal_round_budget")))
        log.write_text(f"Planned synthetic goal: {goal}\n", encoding="utf-8")
        return {"summary": f"Plan for {goal}", "steps": ["Make one measured change"]}

    def propose(self, quest, deployment, incumbent, history, attempt, log, *, goal=None, goal_plan=None):
        self.proposals.append((incumbent["revision"], history))
        self.goal_context.append((goal, goal_plan))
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
    def test_log_prefers_recent_goal_output_over_old_receipts(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            controller = Controller(root, FixtureRunner())
            quest = controller.create({"repository": "https://github.com/example/integers"})["id"]
            workspace = root / "quests" / quest
            try:
                for index in range(4):
                    log = workspace / "attempts" / "round-001-try-001" / "result" / f"pair_{index:03}" / "validate.log"
                    log.parent.mkdir(parents=True, exist_ok=True)
                    log.write_text("old benchmark output\n" * 600, encoding="utf-8")
                    os.utime(log, (1, 1))
                plan = workspace / "goals" / "goal-demo" / "plan" / "plan.log"
                plan.parent.mkdir(parents=True)
                plan.write_text("Codex is preparing the new goal.\n", encoding="utf-8")
                log = controller.log(quest)
                self.assertLessEqual(len(log), 24000)
                self.assertTrue(log.endswith("=== goals/goal-demo/plan/plan.log ===\nCodex is preparing the new goal."))
            finally:
                controller.close()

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

    def test_completed_quest_accepts_goal_without_replacing_incumbent_or_receipts(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            runner = FixtureRunner()
            controller = Controller(root, runner)
            quest = controller.create({
                "repository": "https://github.com/example/integers",
                "rounds": 1, "repeats": 2, "min_speedup": 1.10,
            })["id"]
            try:
                controller.action(quest, "deploy")
                wait_for(controller, quest, "deployed")
                controller.action(quest, "start")
                completed = wait_for(controller, quest, "completed")
                self.assertEqual(len(completed["rounds"]), 1)
                old_receipt = root / "quests" / quest / completed["rounds"][0]["attempts"][0]["result_dir"] / "receipt.json"
                old_bytes = old_receipt.read_bytes()
                original_incumbent = completed["incumbent"]["revision"]

                accepted = controller.submit_goal(quest, "Reduce the measured runtime further", rounds=2)
                self.assertEqual(accepted["id"], quest)
                result = wait_for(controller, quest, "completed")
                self.assertEqual(result["id"], quest)
                self.assertEqual(result["incumbent"]["revision"], original_incumbent)
                self.assertEqual(len(result["rounds"]), 3)
                goal = result["goals"][0]
                self.assertEqual(goal["text"], "Reduce the measured runtime further")
                self.assertEqual(goal["rounds"], 2)
                self.assertEqual(goal["status"], "completed")
                self.assertEqual((goal["first_round"], goal["last_round"]), (2, 3))
                self.assertEqual(goal["plan"]["steps"], ["Make one measured change"])
                self.assertEqual(runner.plans[-1], (goal["text"], 2))
                for row in result["rounds"][1:]:
                    self.assertEqual(row["goal_id"], goal["id"])
                    self.assertEqual(row["attempts"][0]["goal_id"], goal["id"])
                self.assertEqual(old_receipt.read_bytes(), old_bytes)
                self.assertEqual(len(result["baseline_qualification"]["attempts"]), 1)
            finally:
                controller.close()

    def test_goal_submission_from_fresh_draft_deploys_and_runs_once(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            runner = FixtureRunner()
            controller = Controller(root, runner)
            quest = controller.create({
                "repository": "https://github.com/example/integers",
                "rounds": 1, "repeats": 2, "min_speedup": 1.10,
            })["id"]
            try:
                accepted = controller.submit_goal(quest, "Optimize the example", rounds=1)
                self.assertEqual(accepted["id"], quest)
                self.assertIn(accepted["status"], {"deploying", "running"})
                self.assertEqual(len(accepted["goals"]), 1)
                queued = controller.submit_goal(quest, "Then reduce memory use", rounds=1)
                self.assertEqual(queued["id"], quest)
                self.assertEqual(len(queued["goals"]), 2)
                result = wait_for(controller, quest, "completed")
                self.assertEqual(len(result["rounds"]), 2)
                self.assertEqual([goal["status"] for goal in result["goals"]], ["completed", "completed"])
                self.assertEqual([row["goal_id"] for row in result["rounds"]],
                                 [goal["id"] for goal in result["goals"]])
                self.assertEqual([(goal["first_round"], goal["last_round"])
                                  for goal in result["goals"]], [(1, 1), (2, 2)])
            finally:
                controller.close()

"""Durable, generic multi-round optimization quests for the BioOpt studio.

The controller only schedules work when ``deploy``, ``start``, or ``resume`` is
explicitly requested. Each qualification/comparison attempt gets new immutable
manifests and a fresh result directory. A promoted incumbent is always backed by
the complete paired-benchmark receipt that qualified it.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path, PurePosixPath
import re
import sys
import threading
import traceback
from typing import Any
import uuid

from ..benchmark import run_benchmark
from .store import append_jsonl, read_json, write_json


_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,100}$")
_ALLOWED_STATES = {
    "created", "deploying", "deployed", "running", "pausing", "paused",
    "completed", "failed", "interrupted",
}
_MAX_ROUNDS = 20
_MAX_REPEATS = 10
_MAX_TIMEOUT_SECONDS = 3600


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _safe_str(value: Any, name: str, *, optional: bool = False) -> str | None:
    if optional and value is None:
        return None
    if not isinstance(value, str) or not value.strip() or "\0" in value:
        raise ValueError(f"{name} must be a nonempty string")
    return value.strip()


def _bounded_int(value: Any, name: str, default: int, maximum: int) -> int:
    if value is None:
        value = default
    if type(value) is not int or not 1 <= value <= maximum:
        raise ValueError(f"{name} must be an integer between 1 and {maximum}")
    return value


def _normalise_config(config: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(config, dict):
        raise ValueError("config must be a JSON object")
    value = deepcopy(config)
    value["repository"] = _safe_str(value.get("repository"), "repository")
    if value.get("ref") == "":
        value["ref"] = None
    value["ref"] = _safe_str(value.get("ref"), "ref", optional=True)
    if value.get("data") in (None, "") and value.get("test_data") not in (None, ""):
        value["data"] = value["test_data"]
    if value.get("data") not in (None, ""):
        value["data"] = _safe_str(value["data"], "data")
    else:
        value["data"] = None
    # Runner plans historically call this field test_data; retain both spellings
    # so callers and manifests can use the generic ``data`` name.
    value["test_data"] = value.get("data")
    if value.get("hint") not in (None, ""):
        value["hint"] = _safe_str(value["hint"], "hint")
    else:
        value["hint"] = None
    value["rounds"] = _bounded_int(value.get("rounds"), "rounds", 3, _MAX_ROUNDS)
    value["repeats"] = _bounded_int(value.get("repeats"), "repeats", 3, _MAX_REPEATS)
    value["timeout_seconds"] = _bounded_int(
        value.get("timeout_seconds"), "timeout_seconds", 300, _MAX_TIMEOUT_SECONDS
    )
    minimum = value.get("min_speedup", 1.05)
    if type(minimum) not in (float, int) or not math.isfinite(minimum) or minimum < 1.0:
        raise ValueError("min_speedup must be finite and at least 1.0")
    value["min_speedup"] = float(minimum)
    return value


def _safe_outputs(value: Any) -> list[str]:
    if not isinstance(value, list) or any(not isinstance(item, str) or not item for item in value):
        raise ValueError("deployment outputs must be a list of relative file paths")
    result = []
    for name in value:
        path = PurePosixPath(name)
        if (path.is_absolute() or "\0" in name or "\\" in name or ".." in path.parts
                or not path.parts or path.as_posix() != name):
            raise ValueError(f"output path must remain within the run output directory: {name!r}")
        result.append(path.as_posix())
    if len(result) > 100:
        raise ValueError("deployment.outputs cannot declare more than 100 files")
    if len(set(result)) != len(result):
        raise ValueError("deployment outputs must not contain duplicate paths")
    return result


def _path_text(
    value: Any, name: str, *, required: bool = True, preserve_symlink: bool = False,
) -> str | None:
    if value is None and not required:
        return None
    text = _safe_str(value, name)
    path = Path(text)
    if not path.is_absolute():
        raise ValueError(f"{name} must be an absolute path returned by the runner")
    return os.path.normpath(str(path if preserve_symlink else path.resolve()))


def _write_manifest(path: Path, value: dict[str, Any]) -> None:
    # Manifests are evidence. Do not rewrite them after the benchmark begins.
    if path.exists():
        raise FileExistsError(f"refusing to replace immutable manifest: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")


def _expand_runner_argv(
    template: Any,
    *,
    source: str,
    interpreter: str,
    data: str | None,
    adapter: str | None,
) -> list[str]:
    if not isinstance(template, list) or not template:
        raise ValueError("runner command must be a nonempty argv list")
    replacements = {
        "{source}": source,
        "{python}": interpreter,
        "{data}": data or "",
        "{adapter}": adapter or "",
    }
    result: list[str] = []
    for item in template:
        if not isinstance(item, str) or "\0" in item:
            raise ValueError("runner command arguments must be strings without NUL bytes")
        if item == "{data}" and data is None:
            continue
        if item == "{adapter}" and adapter is None:
            continue
        expanded = item
        for key, replacement in replacements.items():
            expanded = expanded.replace(key, replacement)
        result.append(expanded)
    if not result or not result[0]:
        raise ValueError("expanded runner command is empty")
    return result


def _expand_validate_argv(template: list[str], *, interpreter: str, adapter: str | None) -> list[str]:
    if not isinstance(template, list) or not template:
        raise ValueError("deployment validate command must be a nonempty argv list")
    replacements = {"{python}": interpreter, "{adapter}": adapter or ""}
    result = []
    for item in template:
        if not isinstance(item, str) or "\0" in item:
            raise ValueError("validate command arguments must be strings without NUL bytes")
        if item == "{adapter}" and adapter is None:
            continue
        expanded = item
        for key, replacement in replacements.items():
            expanded = expanded.replace(key, replacement)
        result.append(expanded)
    if not result:
        raise ValueError("expanded validate command is empty")
    return result


def _benchmark_command(
    argv: list[str], *, output: str | None, protected: tuple[str, ...], cwd: str | None,
) -> list[str]:
    # The parent-owned wrapper applies a read-only root, no network, writable
    # output/temp directories, and masks protected paired outputs.
    from .sandbox import evaluation_command

    return evaluation_command(argv, output=output, protected=protected, cwd=cwd)


class Controller:
    """Manage persisted quests and dispatch one sequential optimization worker.

    ``root`` is the studio state directory. Each quest lives under
    ``root/quests/<id>/``. ``runner`` implements ``prepare`` and ``propose`` as
    described in the studio runner contract.
    """

    def __init__(self, root: Path, runner: Any):
        self.root = Path(root).expanduser().resolve()
        self.quests_dir = self.root / "quests"
        self.quests_dir.mkdir(parents=True, exist_ok=True)
        self.runner = runner
        self._lock = threading.RLock()
        self._workers: dict[str, threading.Thread] = {}
        self._closing = False
        self._recover_running_quests()

    def _quest_dir(self, quest_id: str) -> Path:
        if not isinstance(quest_id, str) or not _ID_RE.fullmatch(quest_id):
            raise KeyError(f"unknown quest: {quest_id!r}")
        return self.quests_dir / quest_id

    def _state_path(self, quest_id: str) -> Path:
        return self._quest_dir(quest_id) / "quest.json"

    def _read_state(self, quest_id: str) -> dict[str, Any]:
        path = self._state_path(quest_id)
        if not path.is_file():
            raise KeyError(f"unknown quest: {quest_id}")
        state = read_json(path)
        # Read older persisted quest schemas through the current API without
        # making GET itself launch work or rewrite prior history.
        state.setdefault("goals", [])
        state.setdefault("goal_start_requested", False)
        return state

    def _save(self, state: dict[str, Any], event: str | None = None, detail: dict[str, Any] | None = None) -> None:
        now = _now()
        state["updated_at"] = now
        directory = self._quest_dir(state["id"])
        write_json(directory / "quest.json", state)
        if event:
            append_jsonl(directory / "events.jsonl", {
                "at": now, "event": event, "status": state.get("status"),
                "detail": detail or {},
            })

    def _recover_running_quests(self) -> None:
        with self._lock:
            for state_path in self.quests_dir.glob("*/quest.json"):
                try:
                    state = read_json(state_path)
                except (OSError, ValueError, json.JSONDecodeError):
                    continue
                if state.get("status") not in {"running", "pausing", "deploying"}:
                    continue
                if self._reconcile_completed_receipt(state, state_path.parent):
                    if state.get("status") != "failed":
                        state["status"] = "interrupted"
                        state["error"] = "controller stopped after the last recorded benchmark receipt; resume to continue"
                    state["pause_requested"] = False
                    state["active_round"] = None
                    self._save(state, "recovered_from_receipt", {"status": state.get("status")})
                    continue
                if state.get("status") == "deploying" and state.get("deployment") is None:
                    state["status"] = "interrupted"
                    state["error"] = "controller stopped during deployment; deploy again to prepare a fresh checkout"
                else:
                    state["status"] = "interrupted"
                    state["error"] = "controller stopped during active work; resume will create a new attempt directory"
                state["pause_requested"] = False
                self._interrupt_active_attempt(state)
                self._save(state, "recovered_interrupted", {"reason": state["error"]})

    @staticmethod
    def _reconcile_completed_receipt(state: dict[str, Any], quest_dir: Path) -> bool:
        """Commit a finished benchmark receipt if the process died before state save."""
        active = state.get("active_round")
        if active == "qualification":
            qualification = state.get("baseline_qualification") or {}
            attempt = next((item for item in reversed(qualification.get("attempts", []))
                           if item.get("status") == "running"), None)
        elif isinstance(active, str) and active.startswith("round:"):
            try:
                index = int(active.split(":", 1)[1])
            except ValueError:
                return False
            round_state = next((item for item in state.get("rounds", []) if item.get("index") == index), None)
            attempt = next((item for item in reversed((round_state or {}).get("attempts", []))
                            if item.get("status") == "running"), None)
        else:
            return False
        if not attempt or not isinstance(attempt.get("directory"), str):
            return False
        result_dir = quest_dir / attempt["directory"] / "result"
        receipt_path = result_dir / "receipt.json"
        try:
            receipt = read_json(receipt_path)
        except (OSError, ValueError, json.JSONDecodeError):
            return False
        status = receipt.get("status")
        attempt["result_dir"] = str(result_dir.relative_to(quest_dir))
        attempt["receipt"] = receipt
        attempt["ended_at"] = _now()
        if active == "qualification":
            if status in {"incomplete", "interrupted", None}:
                qualification["status"] = "interrupted"
                attempt["status"] = "interrupted"
            elif status == "pass":
                qualification["status"] = "pass"
                attempt["status"] = "pass"
            else:
                qualification["status"] = "failed"
                attempt["status"] = status or "failed"
                state["status"] = "failed"
                state["error"] = f"baseline failed self-qualification with status {status!r}"
            if status == "pass":
                deployment = state.get("deployment") or {}
                state["incumbent"] = {
                    "source": deployment.get("source"),
                    "revision": deployment.get("revision"),
                    "qualification_attempt": attempt.get("attempt_id"),
                    "qualification_receipt": receipt,
                }
            return True
        round_state = next(item for item in state.get("rounds", []) if item.get("index") == index)
        if status == "pass":
            attempt["status"] = "promoted"
            round_state["status"] = "promoted"
            state["incumbent"] = {
                "source": attempt.get("source"),
                "revision": attempt.get("revision"),
                "promoted_round": index,
                "promoted_attempt": attempt.get("attempt_id"),
                "qualification_receipt": receipt,
            }
        elif status in {"incomplete", "interrupted", None}:
            attempt["status"] = "interrupted"
            round_state["status"] = "interrupted"
        else:
            attempt["status"] = "rejected"
            attempt["rejection_status"] = status
            round_state["status"] = "rejected"
        return True

    @staticmethod
    def _interrupt_active_attempt(state: dict[str, Any]) -> None:
        active = state.get("active_round")
        if active == "qualification":
            qualification = state.get("baseline_qualification")
            if isinstance(qualification, dict):
                for attempt in reversed(qualification.get("attempts", [])):
                    if attempt.get("status") == "running":
                        attempt["status"] = "interrupted"
                        attempt["ended_at"] = _now()
                        break
        elif isinstance(active, str) and active.startswith("round:"):
            try:
                index = int(active.split(":", 1)[1])
            except ValueError:
                return
            for round_state in state.get("rounds", []):
                if round_state.get("index") == index:
                    for attempt in reversed(round_state.get("attempts", [])):
                        if attempt.get("status") == "running":
                            attempt["status"] = "interrupted"
                            attempt["ended_at"] = _now()
                            break
                    round_state["status"] = "interrupted"
                    break
        state["active_round"] = None

    def list(self) -> list[dict[str, Any]]:
        with self._lock:
            states = []
            for path in self.quests_dir.glob("*/quest.json"):
                try:
                    state = read_json(path)
                except (OSError, ValueError, json.JSONDecodeError):
                    continue
                states.append({
                    "id": state.get("id"),
                    "repository": state.get("config", {}).get("repository"),
                    "status": state.get("status"),
                    "created_at": state.get("created_at"),
                    "updated_at": state.get("updated_at"),
                    "rounds_completed": sum(
                        1 for item in state.get("rounds", [])
                        if item.get("status") in {"promoted", "rejected", "no_change", "failed"}
                    ),
                    "rounds_total": state.get("config", {}).get("rounds"),
                    "promoted_count": sum(1 for item in state.get("rounds", []) if item.get("status") == "promoted"),
                    "best_speedup": next((
                        attempt.get("receipt", {}).get("summary", {}).get("median_paired_speedup")
                        for item in reversed(state.get("rounds", []))
                        if item.get("status") == "promoted"
                        for attempt in reversed(item.get("attempts", []))
                        if attempt.get("status") == "promoted"
                    ), None),
                    "incumbent_revision": (state.get("incumbent") or {}).get("revision"),
                    "error": state.get("error"),
                })
            states.sort(key=lambda item: item.get("created_at") or "", reverse=True)
            return states

    def get(self, quest_id: str) -> dict[str, Any]:
        with self._lock:
            return deepcopy(self._read_state(quest_id))

    def create(self, config: dict[str, Any]) -> dict[str, Any]:
        normalized = _normalise_config(config)
        with self._lock:
            if self._closing:
                raise RuntimeError("controller is closing")
            quest_id = "quest-" + uuid.uuid4().hex[:16]
            directory = self._quest_dir(quest_id)
            directory.mkdir(parents=True, exist_ok=False)
            (directory / "attempts").mkdir()
            state = {
                "schema_version": 1,
                "id": quest_id,
                "config": normalized,
                "status": "created",
                "created_at": _now(),
                "updated_at": _now(),
                "deployment": None,
                "baseline_qualification": {"status": "pending", "attempts": []},
                "incumbent": None,
                "rounds": [],
                "goals": [],
                "goal_start_requested": False,
                "active_round": None,
                "pause_requested": False,
                "error": None,
            }
            self._save(state, "created")
            return deepcopy(state)

    def _active_job(self, except_id: str | None = None) -> str | None:
        for path in self.quests_dir.glob("*/quest.json"):
            try:
                state = read_json(path)
            except (OSError, ValueError, json.JSONDecodeError):
                continue
            if state.get("id") == except_id:
                continue
            if state.get("status") in {"deploying", "running", "pausing"}:
                return str(state.get("id"))
        return None

    def submit_goal(self, quest_id: str, goal: str, rounds: int | None = None) -> dict[str, Any]:
        """Persist an explicit natural-language goal and start or queue its campaign."""
        text = _safe_str(goal, "goal")
        if len(text) > 4000:
            raise ValueError("goal must be at most 4000 characters")
        with self._lock:
            state = self._read_state(quest_id)
            if self._closing:
                raise RuntimeError("controller is closing")
            allowed = {"created", "deploying", "deployed", "running", "pausing",
                       "paused", "completed", "failed", "interrupted"}
            if state.get("status") not in allowed:
                raise ValueError(f"cannot submit a goal in state {state.get('status')!r}")
            if state.get("status") not in {"deploying", "running", "pausing", "paused"}:
                other = self._active_job(except_id=quest_id)
                if other:
                    raise RuntimeError(f"quest {other} is already running in this studio")
            budget = _bounded_int(rounds, "rounds", 3, _MAX_ROUNDS)
            goals = state.setdefault("goals", [])
            entry = {
                "id": "goal-" + uuid.uuid4().hex[:16],
                "text": text,
                "rounds": budget,
                "status": "queued",
                "created_at": _now(),
                "first_round": None,
                "last_round": None,
            }
            goals.append(entry)
            status = state["status"]
            if status in {"created", "deploying"} or not state.get("deployment"):
                state["goal_start_requested"] = True
                self._save(state, "goal_queued", {"goal_id": entry["id"], "rounds": budget})
                if status != "deploying":
                    return self._deploy(quest_id)
                return deepcopy(state)

            self._save(state, "goal_queued", {"goal_id": entry["id"], "rounds": budget})
            if status in {"running", "pausing", "paused"}:
                # The current worker will pick this up at a round boundary. A
                # paused quest stays paused until its owner explicitly resumes.
                return deepcopy(state)

            # A just-completed worker may still be in its finally block. Leave
            # a durable handoff flag for it instead of rejecting the submission.
            previous = self._workers.get(quest_id)
            if previous is not None and previous.is_alive():
                state["goal_start_requested"] = True
                self._save(state, "goal_handoff_pending", {"goal_id": entry["id"]})
                return deepcopy(state)
            self._launch_worker_locked(quest_id, state, "goal_campaign_started")
            return deepcopy(state)

    def _launch_worker_locked(self, quest_id: str, state: dict[str, Any], event: str) -> None:
        if self._closing:
            raise RuntimeError("controller is closing")
        other = self._active_job(except_id=quest_id)
        if other:
            raise RuntimeError(f"quest {other} is already running in this studio")
        previous = self._workers.get(quest_id)
        if previous is not None and previous.is_alive() and previous is not threading.current_thread():
            raise RuntimeError("the previous worker is still finishing its checkpoint")
        state["status"] = "running"
        state["pause_requested"] = False
        state["goal_start_requested"] = False
        state["error"] = None
        self._save(state, event)
        worker = threading.Thread(target=self._worker, args=(quest_id,),
                                  name=f"bioopt-{quest_id}", daemon=True)
        self._workers[quest_id] = worker
        worker.start()

    def _dispatch_pending_goal_locked(self, quest_id: str) -> None:
        if self._closing:
            return
        try:
            state = self._read_state(quest_id)
        except KeyError:
            return
        if not state.get("goal_start_requested"):
            return
        if state.get("status") not in {"deployed", "completed", "failed", "interrupted"}:
            return
        if not state.get("deployment"):
            return
        try:
            self._launch_worker_locked(quest_id, state, "goal_campaign_started")
        except RuntimeError:
            # Keep the handoff durable; a later explicit action can dispatch it.
            self._save(state, "goal_handoff_waiting")

    def action(self, quest_id: str, action: str) -> dict[str, Any]:
        if action not in {"deploy", "start", "pause", "resume"}:
            raise ValueError("action must be one of: deploy, start, pause, resume")
        if action == "deploy":
            return self._deploy(quest_id)
        with self._lock:
            state = self._read_state(quest_id)
            if self._closing:
                raise RuntimeError("controller is closing")
            if action == "pause":
                if state["status"] not in {"running", "pausing"}:
                    raise ValueError(f"cannot pause a quest in state {state['status']!r}")
                state["pause_requested"] = True
                state["status"] = "pausing"
                self._save(state, "pause_requested")
                return deepcopy(state)
            if action == "start":
                if state["status"] != "deployed":
                    raise ValueError("start requires a deployed quest")
                if not state.get("deployment"):
                    raise ValueError("deploy the quest before starting it")
            else:  # resume
                if state["status"] not in {"paused", "interrupted"}:
                    raise ValueError(f"cannot resume a quest in state {state['status']!r}")
                if not state.get("deployment"):
                    raise ValueError("the quest has no prepared deployment; deploy it first")
            other = self._active_job(except_id=quest_id)
            if other:
                raise RuntimeError(f"quest {other} is already running in this studio")
            old_worker = self._workers.get(quest_id)
            if old_worker is not None and old_worker.is_alive():
                raise RuntimeError("the previous worker is still finishing its checkpoint")
            state["status"] = "running"
            state["pause_requested"] = False
            state["goal_start_requested"] = False
            state["error"] = None
            self._save(state, "started" if action == "start" else "resumed")
            worker = threading.Thread(target=self._worker, args=(quest_id,), name=f"bioopt-{quest_id}", daemon=True)
            self._workers[quest_id] = worker
            worker.start()
            return deepcopy(state)

    def _deploy(self, quest_id: str) -> dict[str, Any]:
        with self._lock:
            state = self._read_state(quest_id)
            if self._closing:
                raise RuntimeError("controller is closing")
            if state["status"] == "deployed":
                return deepcopy(state)
            if state["status"] not in {"created", "failed", "interrupted"} or state.get("deployment") is not None:
                raise ValueError(f"cannot deploy a quest in state {state['status']!r}")
            other = self._active_job(except_id=quest_id)
            if other:
                raise RuntimeError(f"quest {other} is already running in this studio")
            state["status"] = "deploying"
            state["error"] = None
            self._save(state, "deployment_started")
            worker = threading.Thread(
                target=self._deployment_worker, args=(quest_id,),
                name=f"bioopt-deploy-{quest_id}", daemon=True,
            )
            self._workers[quest_id] = worker
            worker.start()
            return deepcopy(state)

    def _deployment_worker(self, quest_id: str) -> None:
        try:
            state = self.get(quest_id)
            directory = self._quest_dir(quest_id)
            log_path = directory / "deploy.log"
            deployment = self.runner.prepare(directory, deepcopy(state["config"]), log_path)
            deployment = self._validate_deployment(deployment)
        except Exception as exc:
            with self._lock:
                current = self._read_state(quest_id)
                current["status"] = "failed"
                current["error"] = f"deployment failed: {type(exc).__name__}: {exc}"
                current["goal_start_requested"] = False
                for goal in current.get("goals", []):
                    if goal.get("status") == "queued":
                        goal["status"] = "failed"
                        goal["error"] = current["error"]
                self._save(current, "deployment_failed", {"error": current["error"]})
        else:
            with self._lock:
                current = self._read_state(quest_id)
                current["deployment"] = deployment
                current["status"] = "deployed"
                current["error"] = None
                self._save(current, "deployed", {"revision": deployment["revision"]})
                # A caller observing "deployed" can start without waiting for thread teardown.
                self._workers.pop(quest_id, None)
                self._dispatch_pending_goal_locked(quest_id)
        finally:
            with self._lock:
                if self._workers.get(quest_id) is threading.current_thread():
                    self._workers.pop(quest_id, None)
                self._dispatch_pending_goal_locked(quest_id)

    def _validate_deployment(self, deployment: Any) -> dict[str, Any]:
        if not isinstance(deployment, dict):
            raise ValueError("runner.prepare must return an object")
        prepared = deepcopy(deployment)
        prepared["source"] = _path_text(prepared.get("source"), "deployment.source")
        if not Path(prepared["source"]).is_dir():
            raise ValueError("deployment.source must be an existing directory")
        workdir = _safe_str(prepared.get("workdir"), "deployment.workdir")
        workdir_path = Path(workdir)
        if workdir_path.is_absolute():
            workdir_path = workdir_path.resolve(strict=True)
            if not workdir_path.is_dir():
                raise ValueError("absolute deployment.workdir must be an existing directory")
            prepared["workdir"] = os.path.normpath(str(workdir_path))
        else:
            relative_workdir = PurePosixPath(workdir)
            if (workdir != "." and ("\\" in workdir or "\0" in workdir
                    or ".." in relative_workdir.parts or not relative_workdir.parts
                    or relative_workdir.as_posix() != workdir)):
                raise ValueError("deployment.workdir must be '.' or a safe source-relative directory")
            resolved_workdir = (
                Path(prepared["source"]) if workdir == "."
                else Path(prepared["source"]).joinpath(*relative_workdir.parts)
            ).resolve(strict=True)
            try:
                resolved_workdir.relative_to(Path(prepared["source"]).resolve(strict=True))
            except ValueError as exc:
                raise ValueError("deployment.workdir must remain under deployment.source") from exc
            if not resolved_workdir.is_dir():
                raise ValueError("deployment.workdir must point to an existing directory")
            prepared["workdir"] = relative_workdir.as_posix()
        prepared["interpreter"] = _path_text(
            prepared.get("interpreter"), "deployment.interpreter", preserve_symlink=True
        )
        if not Path(prepared["interpreter"]).is_file() or not os.access(prepared["interpreter"], os.X_OK):
            raise ValueError("deployment.interpreter must be an executable file")
        prepared["revision"] = _safe_str(prepared.get("revision"), "deployment.revision")
        prepared["claim_scope"] = _safe_str(prepared.get("claim_scope"), "deployment.claim_scope")
        timing_scope = prepared.get("timing_scope")
        if timing_scope is not None:
            prepared["timing_scope"] = _safe_str(timing_scope, "deployment.timing_scope")
        else:
            prepared["timing_scope"] = "not separately recorded by runner"
        prepared["equivalence_contract"] = _safe_str(
            prepared.get("equivalence_contract"), "deployment.equivalence_contract"
        )
        threads = prepared.get("threads")
        if threads is None:
            try:
                available = len(os.sched_getaffinity(0))
            except (AttributeError, OSError):
                available = os.cpu_count() or 1
            threads = max(1, min(4, available))
        if type(threads) is not int or threads < 1:
            raise ValueError("deployment.threads must be a positive integer")
        prepared["threads"] = threads
        prepared["outputs"] = _safe_outputs(prepared.get("outputs"))
        if not isinstance(prepared.get("run"), list) or not prepared["run"]:
            raise ValueError("deployment.run must be a nonempty argv list")
        prepared["data"] = _path_text(prepared.get("data"), "deployment.data", required=False)
        if prepared["data"] is not None and not Path(prepared["data"]).exists():
            raise ValueError("deployment.data must exist after preparation")
        prepared["adapter"] = _path_text(prepared.get("adapter"), "deployment.adapter", required=False)
        hashes = prepared.get("input_sha256", {})
        if not isinstance(hashes, dict):
            raise ValueError("deployment.input_sha256 must be an object mapping paths to digests")
        for name, digest in hashes.items():
            path = PurePosixPath(name) if isinstance(name, str) else PurePosixPath("/")
            if (not isinstance(name, str) or not isinstance(digest, str) or not digest
                    or path.is_absolute() or "\\" in name or "\0" in name
                    or ".." in path.parts or not path.parts or path.as_posix() != name
                    or not re.fullmatch(r"[0-9a-f]{64}", digest)):
                raise ValueError("deployment.input_sha256 must use normalized quest-relative paths and digests")
        prepared["input_sha256"] = hashes
        validate = prepared.get("validate")
        if validate is not None and (not isinstance(validate, list) or not validate):
            raise ValueError("deployment.validate must be a nonempty argv list")
        comparison = prepared.get("comparison", "exact")
        if not isinstance(comparison, str) or not comparison.strip():
            raise ValueError("deployment.comparison must be a nonempty string")
        prepared["comparison"] = comparison
        return prepared

    def _attempt_directory(self, quest_id: str, name: str) -> Path:
        base = self._quest_dir(quest_id) / "attempts"
        base.mkdir(parents=True, exist_ok=True)
        sequence = 1
        while True:
            path = base / f"{name}-{sequence:03d}"
            try:
                path.mkdir(parents=True, exist_ok=False)
                return path
            except FileExistsError:
                sequence += 1

    def _runner_command(self, deployment: dict[str, Any], source: str) -> list[str]:
        return _expand_runner_argv(
            deployment["run"], source=source, interpreter=deployment["interpreter"],
            data=deployment.get("data"), adapter=deployment.get("adapter"),
        )

    def _validate_command(self, deployment: dict[str, Any], outputs: list[str]) -> list[str]:
        validate = deployment.get("validate")
        if validate:
            return _expand_validate_argv(
                validate, interpreter=deployment["interpreter"], adapter=deployment.get("adapter")
            )
        if deployment.get("comparison", "exact") != "exact":
            raise ValueError(
                f"comparison {deployment['comparison']!r} requires a trusted deployment.validate command"
            )
        if not outputs:
            raise ValueError("exact output comparison requires deployment.outputs")
        return [
            sys.executable, "-m", "bioopt.studio.verify", "{baseline}", "{candidate}",
            "--outputs-json", json.dumps(outputs, ensure_ascii=False, separators=(",", ":")),
        ]

    @staticmethod
    def _source_workdir(deployment: dict[str, Any], source: str) -> str:
        original = Path(deployment["source"])
        workdir = Path(deployment["workdir"])
        if not workdir.is_absolute():
            return str((Path(source) / workdir).resolve())
        try:
            relative = workdir.relative_to(original)
        except ValueError:
            # Older/fake runners may return an absolute shared data workspace.
            return str(workdir)
        return str((Path(source) / relative).resolve())

    def _make_manifests(
        self,
        state: dict[str, Any],
        attempt_dir: Path,
        *,
        baseline: dict[str, Any],
        candidate: dict[str, Any],
        candidate_id: str,
        qualify: bool = False,
    ) -> tuple[Path, Path]:
        deployment = state["deployment"]
        outputs = deployment["outputs"]
        baseline_source = _path_text(baseline.get("source"), "incumbent.source")
        candidate_source = _path_text(candidate.get("source"), "candidate.source")
        if not Path(baseline_source).is_dir() or not Path(candidate_source).is_dir():
            raise ValueError("baseline and candidate source directories must exist")
        baseline_raw = self._runner_command(deployment, baseline_source)
        candidate_raw = self._runner_command(deployment, candidate_source)
        previous_results = tuple(
            str((self._quest_dir(state["id"]) / record["result_dir"]).resolve())
            for record in self._completed_result_records(state)
        )
        if qualify:
            baseline_protected: tuple[str, ...] = ("{candidate}", *previous_results)
            candidate_protected: tuple[str, ...] = ("{baseline}", *previous_results)
        else:
            baseline_protected = ("{candidate}", candidate_source, *previous_results)
            candidate_protected = ("{baseline}", baseline_source, *previous_results)
        baseline_command = _benchmark_command(
            baseline_raw, output="{output}", protected=baseline_protected,
            cwd=self._source_workdir(deployment, baseline_source),
        )
        candidate_command = _benchmark_command(
            candidate_raw, output="{output}", protected=candidate_protected,
            cwd=self._source_workdir(deployment, candidate_source),
        )
        validation_raw = self._validate_command(deployment, outputs)
        validation = _benchmark_command(
            validation_raw, output=None, protected=previous_results, cwd=str(self._quest_dir(state["id"])),
        )
        task: dict[str, Any] = {
            "schema_version": "1.0",
            "case_id": f"{state['id']}-{'qualification' if qualify else f'round-{candidate_id}' }",
            "baseline_revision": str(baseline.get("revision", "unknown")),
            "claim_scope": f"{deployment['claim_scope']}; timing scope: {deployment['timing_scope']}",
            "equivalence_contract": deployment["equivalence_contract"],
            "baseline": baseline_command,
            "validate": validation,
            "input_sha256": deployment["input_sha256"],
            "timeout_seconds": state["config"]["timeout_seconds"],
            "warmups": 0,
            "repeats": state["config"]["repeats"],
        }
        task["threads"] = deployment["threads"]
        if not qualify:
            task["minimum_paired_speedup"] = state["config"]["min_speedup"]
        candidate_manifest = {
            "schema_version": "1.0",
            "case_id": task["case_id"],
            "candidate_id": candidate_id,
            "revision": str(candidate.get("revision", "unknown")),
            "candidate": candidate_command,
        }
        task_path = attempt_dir / "task.json"
        candidate_path = attempt_dir / "candidate.json"
        _write_manifest(task_path, task)
        _write_manifest(candidate_path, candidate_manifest)
        return task_path, candidate_path

    @staticmethod
    def _completed_result_records(state: dict[str, Any]) -> list[dict[str, Any]]:
        records = []
        qualification = state.get("baseline_qualification") or {}
        for attempt in qualification.get("attempts", []):
            if attempt.get("status") == "pass" and attempt.get("result_dir"):
                records.append(attempt)
        for round_state in state.get("rounds", []):
            for attempt in round_state.get("attempts", []):
                if attempt.get("result_dir") and attempt.get("status") in {"promoted", "rejected", "pass", "performance_failed"}:
                    records.append(attempt)
        return records

    def _benchmark(self, state: dict[str, Any], attempt_dir: Path, task: Path, candidate: Path) -> dict[str, Any]:
        from ..contracts import load_spec

        result_dir = attempt_dir / "result"
        spec = load_spec(task, candidate)
        # Runner input_sha256 keys are quest-relative. Workloads get source/data
        # cwd from the trusted wrapper embedded in each immutable command.
        return run_benchmark(spec, result_dir, self._quest_dir(state["id"]))

    @staticmethod
    def _read_attempt_receipt(attempt_dir: Path) -> dict[str, Any] | None:
        try:
            return read_json(attempt_dir / "result" / "receipt.json")
        except (OSError, ValueError, json.JSONDecodeError):
            return None

    @staticmethod
    def _tail(path: Path, limit: int = 1600) -> str:
        if path.is_symlink() or not path.is_file():
            return ""
        try:
            with path.open("rb") as stream:
                stream.seek(0, os.SEEK_END)
                stream.seek(max(0, stream.tell() - limit))
                return stream.read().decode("utf-8", errors="replace").strip()
        except OSError:
            return ""

    def _attempt_evidence_excerpt(self, state: dict[str, Any], attempt: dict[str, Any]) -> str:
        directory = attempt.get("result_dir")
        if not isinstance(directory, str) and isinstance(attempt.get("directory"), str):
            directory = str(Path(attempt["directory"]) / "result")
        if not isinstance(directory, str):
            return ""
        root = self._quest_dir(state["id"])
        try:
            folder = (root / directory).resolve()
            folder.relative_to(root.resolve())
        except (OSError, ValueError):
            return ""
        excerpts = []
        pairs = sorted(path for path in folder.glob("pair_*") if path.is_dir())[-2:]
        for pair in pairs:
            for name in ("baseline.log", "candidate.log", "validate.log"):
                path = pair / name
                content = self._tail(path)
                if content:
                    excerpts.append(f"{pair.name}/{name}:\n{content}")
        return "\n\n".join(excerpts)[-5000:]

    def _worker(self, quest_id: str) -> None:
        try:
            self._execute_quest(quest_id)
        except BaseException as exc:
            details = f"{type(exc).__name__}: {exc}"
            trace = traceback.format_exc()
            with self._lock:
                try:
                    state = self._read_state(quest_id)
                    state["status"] = "failed"
                    state["error"] = details
                    state["active_round"] = None
                    state["pause_requested"] = False
                    for goal in state.get("goals", []):
                        if goal.get("status") in {"planning", "running"}:
                            goal["status"] = "failed"
                            goal["error"] = details
                    self._save(state, "worker_failed", {"error": details, "traceback": trace})
                    with (self._quest_dir(quest_id) / "controller.log").open("a", encoding="utf-8") as stream:
                        stream.write(trace + "\n")
                except Exception:
                    pass
        finally:
            with self._lock:
                if self._workers.get(quest_id) is threading.current_thread():
                    self._workers.pop(quest_id, None)
                self._dispatch_pending_goal_locked(quest_id)

    def _execute_quest(self, quest_id: str) -> None:
        if not self._run_qualification(quest_id):
            with self._lock:
                state = self._read_state(quest_id)
                reason = state.get("error") or "baseline qualification failed"
                for goal in state.get("goals", []):
                    if goal.get("status") == "queued":
                        goal["status"] = "failed"
                        goal["error"] = reason
                if state.get("goals"):
                    self._save(state, "queued_goals_failed_with_baseline", {"error": reason})
            return
        state = self.get(quest_id)
        if not state.get("goals"):
            # Preserve classic Start semantics. If a new goal arrives while
            # this legacy batch is running, switch to it at the next checkpoint.
            for index in range(1, state["config"]["rounds"] + 1):
                state = self.get(quest_id)
                if state.get("goals"):
                    break
                record = next((item for item in state["rounds"] if item.get("index") == index), None)
                if record and record.get("status") in {"promoted", "rejected", "no_change", "failed"}:
                    continue
                if self._pause_at_checkpoint(quest_id):
                    return
                self._run_round(quest_id, index)
                if self._pause_at_checkpoint(quest_id):
                    return

        while True:
            if self._pause_at_checkpoint(quest_id):
                return
            state = self.get(quest_id)
            active = next((goal for goal in state.get("goals", [])
                           if goal.get("status") in {"planning", "running"}), None)
            queued = next((goal for goal in state.get("goals", [])
                           if goal.get("status") == "queued"), None)
            if active is not None or queued is not None:
                if not self._run_goal_campaign(quest_id, (active or queued)["id"]):
                    return
                continue
            with self._lock:
                state = self._read_state(quest_id)
                # A submission can race with the final round. Recheck under the
                # same lock used by submit_goal before completing the quest.
                if any(goal.get("status") in {"queued", "planning", "running"}
                       for goal in state.get("goals", [])):
                    continue
                if state.get("pause_requested"):
                    state["status"] = "paused"
                    state["active_round"] = None
                    state["pause_requested"] = False
                    self._save(state, "paused_at_checkpoint")
                    return
                state["status"] = "completed"
                state["active_round"] = None
                state["pause_requested"] = False
                state["error"] = None
                self._save(state, "completed")
                return

    def _run_goal_campaign(self, quest_id: str, goal_id: str) -> bool:
        with self._lock:
            state = self._read_state(quest_id)
            goal = next((item for item in state.get("goals", []) if item.get("id") == goal_id), None)
            if goal is None:
                raise ValueError(f"unknown goal: {goal_id}")
            if goal.get("status") == "queued":
                next_index = max((item.get("index", 0) for item in state.get("rounds", [])), default=0) + 1
                goal["status"] = "planning"
                goal["first_round"] = next_index
                goal["last_round"] = None
                self._save(state, "goal_planning_started", {"goal_id": goal_id, "first_round": next_index})

        self._ensure_goal_plan(quest_id, goal_id)
        state = self.get(quest_id)
        goal = next(item for item in state.get("goals", []) if item.get("id") == goal_id)
        first_round = goal.get("first_round")
        if type(first_round) is not int or first_round < 1:
            raise ValueError("active goal has no valid first_round")
        for index in range(first_round, first_round + goal["rounds"]):
            if self._pause_at_checkpoint(quest_id):
                return False
            state = self.get(quest_id)
            record = next((item for item in state["rounds"] if item.get("index") == index), None)
            if record and record.get("goal_id") not in (None, goal_id):
                raise ValueError(f"round {index} belongs to a different goal")
            if record and record.get("status") in {"promoted", "rejected", "no_change", "failed"}:
                self._record_goal_round(quest_id, goal_id, index)
                if record.get("status") == "failed":
                    self._fail_goal(quest_id, goal_id, self._round_failure(record))
                    return False
                continue
            self._run_round(quest_id, index, goal_id=goal_id)
            self._record_goal_round(quest_id, goal_id, index)
            state = self.get(quest_id)
            record = next(item for item in state["rounds"] if item.get("index") == index)
            if record.get("status") == "failed":
                self._fail_goal(quest_id, goal_id, self._round_failure(record))
                return False
            if self._pause_at_checkpoint(quest_id):
                return False

        with self._lock:
            state = self._read_state(quest_id)
            goal = next(item for item in state.get("goals", []) if item.get("id") == goal_id)
            if goal.get("status") == "running":
                goal["status"] = "completed"
                self._save(state, "goal_completed", {
                    "goal_id": goal_id, "first_round": goal.get("first_round"),
                    "last_round": goal.get("last_round"),
                })
        return True

    def _ensure_goal_plan(self, quest_id: str, goal_id: str) -> None:
        with self._lock:
            state = self._read_state(quest_id)
            goal = next(item for item in state.get("goals", []) if item.get("id") == goal_id)
            if isinstance(goal.get("plan"), dict):
                if goal.get("status") == "planning":
                    goal["status"] = "running"
                    self._save(state, "goal_plan_restored", {"goal_id": goal_id})
                return
            if goal.get("status") not in {"planning", "running"}:
                return
            deployment = deepcopy(state["deployment"])
            incumbent = deepcopy(state["incumbent"])
            history = self._history(state, include_receipt_status=(
                getattr(self.runner, "policy_version", None) == "G1"
                or getattr(self.runner, "profile_summary", None) is not None
            ))
            text = goal["text"]
            budget = goal["rounds"]
        plan_dir = self._quest_dir(quest_id) / "goals" / goal_id / "plan"
        plan_dir.mkdir(parents=True, exist_ok=True)
        log_path = plan_dir / "plan.log"
        deployment["goal_round_budget"] = budget
        planner = getattr(self.runner, "plan_goal", None)
        if not callable(planner):
            raise ValueError("runner does not implement plan_goal for goal campaigns")
        plan = planner(
            self._quest_dir(quest_id), deployment, incumbent, text, history, plan_dir, log_path
        )
        plan = self._validate_goal_plan(plan)
        with self._lock:
            state = self._read_state(quest_id)
            goal = next(item for item in state.get("goals", []) if item.get("id") == goal_id)
            goal["plan"] = plan
            if goal.get("status") == "planning":
                goal["status"] = "running"
            self._save(state, "goal_plan_saved", {"goal_id": goal_id})

    @staticmethod
    def _validate_goal_plan(plan: Any) -> dict[str, Any]:
        if not isinstance(plan, dict):
            raise ValueError("runner.plan_goal must return an object")
        summary = plan.get("summary")
        steps = plan.get("steps")
        if not isinstance(summary, str) or not summary.strip() or len(summary) > 4000:
            raise ValueError("goal plan summary must be a nonempty string of at most 4000 characters")
        if not isinstance(steps, list) or len(steps) > 20 or any(
            not isinstance(step, str) or not step.strip() or len(step) > 1000 for step in steps
        ):
            raise ValueError("goal plan steps must be a list of at most 20 nonempty strings")
        return {"summary": summary.strip(), "steps": [step.strip() for step in steps]}

    def _record_goal_round(self, quest_id: str, goal_id: str, index: int) -> None:
        with self._lock:
            state = self._read_state(quest_id)
            goal = next(item for item in state.get("goals", []) if item.get("id") == goal_id)
            if isinstance(goal.get("last_round"), int) and goal["last_round"] >= index:
                return
            goal["last_round"] = index
            self._save(state, "goal_round_recorded", {"goal_id": goal_id, "round": index})

    @staticmethod
    def _round_failure(record: dict[str, Any]) -> str:
        attempt = next((item for item in reversed(record.get("attempts", []))
                        if item.get("status") == "failed"), {})
        return attempt.get("error") or f"round {record.get('index')} failed"

    def _fail_goal(self, quest_id: str, goal_id: str, error: str) -> None:
        with self._lock:
            state = self._read_state(quest_id)
            goal = next(item for item in state.get("goals", []) if item.get("id") == goal_id)
            goal["status"] = "failed"
            goal["error"] = error
            state["status"] = "failed"
            state["active_round"] = None
            state["pause_requested"] = False
            state["error"] = f"goal {goal_id} failed: {error}"
            self._save(state, "goal_failed", {"goal_id": goal_id, "error": error})

    def _pause_at_checkpoint(self, quest_id: str) -> bool:
        with self._lock:
            state = self._read_state(quest_id)
            if not state.get("pause_requested"):
                return False
            state["status"] = "paused"
            state["active_round"] = None
            state["pause_requested"] = False
            self._save(state, "paused_at_checkpoint")
            return True

    def _run_qualification(self, quest_id: str) -> bool:
        with self._lock:
            state = self._read_state(quest_id)
            qualification = state["baseline_qualification"]
            if qualification.get("status") == "pass":
                return True
            attempt_dir = self._attempt_directory(quest_id, "qualification")
            attempt = {
                "attempt_id": attempt_dir.name,
                "status": "running",
                "directory": str(attempt_dir.relative_to(self._quest_dir(quest_id))),
                "started_at": _now(),
            }
            qualification.setdefault("attempts", []).append(attempt)
            qualification["status"] = "running"
            state["active_round"] = "qualification"
            self._save(state, "baseline_qualification_started", {"attempt": attempt_dir.name})
            deployment = deepcopy(state["deployment"])
            source = deployment["source"]
            revision = deployment["revision"]
        try:
            reference = {"source": source, "revision": revision}
            task, candidate = self._make_manifests(
                self.get(quest_id), attempt_dir, baseline=reference, candidate=reference,
                candidate_id="baseline-self-check", qualify=True,
            )
            with self._lock:
                state = self._read_state(quest_id)
                current = state["baseline_qualification"]["attempts"][-1]
                current.update({
                    "task_manifest": str(task.relative_to(self._quest_dir(quest_id))),
                    "candidate_manifest": str(candidate.relative_to(self._quest_dir(quest_id))),
                    "result_dir": str((attempt_dir / "result").relative_to(self._quest_dir(quest_id))),
                })
                self._save(state, "baseline_manifests_frozen", {"attempt": current["attempt_id"]})
            receipt = self._benchmark(self.get(quest_id), attempt_dir, task, candidate)
        except Exception as exc:
            with self._lock:
                state = self._read_state(quest_id)
                qualification = state["baseline_qualification"]
                current = qualification["attempts"][-1]
                receipt = self._read_attempt_receipt(attempt_dir)
                if receipt is not None:
                    current["result_dir"] = str((attempt_dir / "result").relative_to(self._quest_dir(quest_id)))
                    current["receipt"] = receipt
                current.update(status="failed", ended_at=_now(), error=f"{type(exc).__name__}: {exc}")
                qualification["status"] = "failed"
                state["status"] = "failed"
                state["active_round"] = None
                state["error"] = f"baseline qualification failed: {type(exc).__name__}: {exc}"
                self._save(state, "baseline_qualification_failed", {"error": state["error"]})
            return False
        with self._lock:
            state = self._read_state(quest_id)
            qualification = state["baseline_qualification"]
            current = qualification["attempts"][-1]
            current["result_dir"] = str((attempt_dir / "result").relative_to(self._quest_dir(quest_id)))
            current["receipt"] = receipt
            current["ended_at"] = _now()
            if receipt.get("status") == "pass":
                current["status"] = "pass"
                qualification["status"] = "pass"
                state["incumbent"] = {
                    "source": source,
                    "revision": revision,
                    "qualification_attempt": current["attempt_id"],
                    "qualification_receipt": receipt,
                }
                state["active_round"] = None
                self._save(state, "baseline_qualified", {"revision": revision, "receipt": receipt.get("status")})
            else:
                current["status"] = receipt.get("status", "failed")
                qualification["status"] = "failed"
                state["status"] = "failed"
                state["active_round"] = None
                state["error"] = f"baseline failed self-qualification with status {receipt.get('status')!r}"
                self._save(state, "baseline_qualification_failed", {"receipt_status": receipt.get("status")})
                return False
        return not self._pause_at_checkpoint(quest_id)

    def _history(self, state: dict[str, Any], *, include_receipt_status: bool = False) -> list[dict[str, Any]]:
        history: list[dict[str, Any]] = []
        qualification = state.get("baseline_qualification") or {}
        if qualification.get("status") == "pass":
            qualified_attempt = next((
                attempt for attempt in reversed(qualification.get("attempts", []))
                if attempt.get("status") == "pass"
            ), {})
            receipt = (state.get("incumbent") or {}).get("qualification_receipt") or {}
            history.append({
                "kind": "baseline_self_qualification",
                "revision": state.get("deployment", {}).get("revision"),
                "status": receipt.get("status"),
                "summary": receipt.get("summary"),
                "receipt_path": qualified_attempt.get("result_dir"),
                "log_excerpt": self._attempt_evidence_excerpt(state, qualified_attempt),
            })
        last_comparison = None
        for item in state.get("rounds", []):
            for attempt in item.get("attempts", []):
                evidence = {
                    "round": item.get("index"),
                    "attempt_id": attempt.get("attempt_id"),
                    "revision": attempt.get("revision"),
                    "hypothesis": attempt.get("hypothesis"),
                    "status": attempt.get("status"),
                    "summary": (attempt.get("receipt") or {}).get("summary"),
                    "receipt_path": attempt.get("result_dir"),
                    "error": attempt.get("error"),
                    "rejection_reason": attempt.get("error") or attempt.get("rejection_status"),
                    "log_excerpt": self._attempt_evidence_excerpt(state, attempt),
                }
                history.append(evidence)
                if include_receipt_status:
                    evidence["receipt_status"] = (attempt.get("receipt") or {}).get("status")
                if attempt.get("receipt") is not None:
                    last_comparison = evidence
        if last_comparison is not None:
            comparison = {
                "kind": "last_comparison",
                "round": last_comparison.get("round"),
                "revision": last_comparison.get("revision"),
                "status": last_comparison.get("status"),
                "summary": last_comparison.get("summary"),
                "rejection_reason": last_comparison.get("rejection_reason"),
                "log_excerpt": last_comparison.get("log_excerpt"),
            }
            if include_receipt_status:
                comparison["receipt_status"] = last_comparison.get("receipt_status")
            history.append(comparison)
        return history

    def _run_round(self, quest_id: str, index: int, *, goal_id: str | None = None) -> None:
        with self._lock:
            state = self._read_state(quest_id)
            record = next((item for item in state["rounds"] if item.get("index") == index), None)
            if record is None:
                record = {"index": index, "status": "running", "attempts": []}
                if goal_id is not None:
                    record["goal_id"] = goal_id
                state["rounds"].append(record)
            elif goal_id is not None:
                if record.get("goal_id") not in (None, goal_id):
                    raise ValueError(f"round {index} belongs to a different goal")
                record["goal_id"] = goal_id
            record["status"] = "running"
            attempt_dir = self._attempt_directory(quest_id, f"round-{index:03d}-try")
            attempt = {
                "attempt_id": attempt_dir.name,
                "status": "running",
                "directory": str(attempt_dir.relative_to(self._quest_dir(quest_id))),
                "started_at": _now(),
            }
            if goal_id is not None:
                attempt["goal_id"] = goal_id
            record.setdefault("attempts", []).append(attempt)
            state["active_round"] = f"round:{index}"
            incumbent = deepcopy(state["incumbent"])
            deployment = deepcopy(state["deployment"])
            goal_record = next((item for item in state.get("goals", [])
                                if item.get("id") == goal_id), None) if goal_id else None
            goal_text = goal_record.get("text") if goal_record else None
            goal_plan = deepcopy(goal_record.get("plan")) if goal_record else None
            if state["config"].get("hint"):
                deployment["task_guidance"] = state["config"]["hint"]
            include_receipt_status = (
                getattr(self.runner, "policy_version", None) == "G1"
                or getattr(self.runner, "profile_summary", None) is not None
            )
            history = self._history(state, include_receipt_status=include_receipt_status)
            self._save(state, "optimization_round_started", {
                "round": index, "attempt": attempt_dir.name, "goal_id": goal_id,
            })
            log_path = attempt_dir / "proposal.log"
        try:
            if goal_id is None:
                proposal = self.runner.propose(
                    self._quest_dir(quest_id), deployment, incumbent, history, attempt_dir, log_path
                )
            else:
                proposal = self.runner.propose(
                    self._quest_dir(quest_id), deployment, incumbent, history, attempt_dir, log_path,
                    goal=goal_text, goal_plan=goal_plan,
                )
            if not isinstance(proposal, dict):
                raise ValueError("runner.propose must return an object")
            proposed = deepcopy(proposal)
            proposed["source"] = _path_text(proposed.get("source"), "proposal.source")
            proposed["revision"] = _safe_str(proposed.get("revision"), "proposal.revision")
            proposed["hypothesis"] = _safe_str(proposed.get("hypothesis"), "proposal.hypothesis")
            if type(proposed.get("changed")) is not bool:
                raise ValueError("proposal.changed must be a boolean")
            if not Path(proposed["source"]).is_dir():
                raise ValueError("proposal source directory does not exist")
            patch_text = proposed.get("patch")
            if patch_text is not None and not isinstance(patch_text, str):
                raise ValueError("proposal.patch must be a string or null")
            patch_bytes = len(patch_text.encode("utf-8", "surrogateescape")) if patch_text is not None else None
            if patch_text is not None and patch_bytes > 1024 * 1024:
                patch_text = None
            patch_path = proposed.get("patch_path")
            if patch_path is not None:
                patch_path = _path_text(patch_path, "proposal.patch_path")
                try:
                    Path(patch_path).relative_to(attempt_dir.resolve())
                except ValueError as exc:
                    raise ValueError("proposal.patch_path must remain within its attempt directory") from exc
            patch_sha256 = proposed.get("patch_sha256")
            if patch_sha256 is not None and (
                not isinstance(patch_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", patch_sha256)
            ):
                raise ValueError("proposal.patch_sha256 must be a lowercase SHA-256 digest")
            declared_patch_bytes = proposed.get("patch_bytes", patch_bytes)
            if declared_patch_bytes is not None and (type(declared_patch_bytes) is not int or declared_patch_bytes < 0):
                raise ValueError("proposal.patch_bytes must be a nonnegative integer")
            with self._lock:
                state = self._read_state(quest_id)
                record = next(item for item in state["rounds"] if item.get("index") == index)
                current = record["attempts"][-1]
                current.update({
                    "source": proposed["source"],
                    "revision": proposed["revision"],
                    "hypothesis": proposed["hypothesis"],
                    "changed": proposed["changed"],
                    "patch": patch_text,
                    "patch_path": patch_path,
                    "patch_sha256": patch_sha256,
                    "patch_bytes": declared_patch_bytes,
                    "policy_version": proposed.get("policy_version"),
                    "policy_triggered": proposed.get("policy_triggered"),
                    "policy_trigger_evidence": proposed.get("policy_trigger_evidence"),
                })
                if not proposed["changed"]:
                    current.update(status="no_change", ended_at=_now())
                    record["status"] = "no_change"
                    state["active_round"] = None
                    self._save(state, "proposal_no_change", {"round": index, "revision": proposed["revision"]})
                    return
                state["active_round"] = f"round:{index}"
                self._save(state, "proposal_created", {"round": index, "revision": proposed["revision"]})
                incumbent = deepcopy(state["incumbent"])
                baseline = {"source": incumbent["source"], "revision": incumbent["revision"]}
                candidate = {"source": proposed["source"], "revision": proposed["revision"]}
                candidate_id = f"round-{index:03d}-{attempt_dir.name}"
            task, candidate_manifest = self._make_manifests(
                self.get(quest_id), attempt_dir, baseline=baseline, candidate=candidate,
                candidate_id=candidate_id,
            )
            with self._lock:
                state = self._read_state(quest_id)
                record = next(item for item in state["rounds"] if item.get("index") == index)
                current = record["attempts"][-1]
                current.update({
                    "task_manifest": str(task.relative_to(self._quest_dir(quest_id))),
                    "candidate_manifest": str(candidate_manifest.relative_to(self._quest_dir(quest_id))),
                    "result_dir": str((attempt_dir / "result").relative_to(self._quest_dir(quest_id))),
                })
                self._save(state, "benchmark_manifests_frozen", {
                    "round": index, "attempt": current["attempt_id"],
                })
            receipt = self._benchmark(self.get(quest_id), attempt_dir, task, candidate_manifest)
        except Exception as exc:
            with self._lock:
                state = self._read_state(quest_id)
                record = next(item for item in state["rounds"] if item.get("index") == index)
                current = record["attempts"][-1]
                receipt = self._read_attempt_receipt(attempt_dir)
                if receipt is not None:
                    current["result_dir"] = str((attempt_dir / "result").relative_to(self._quest_dir(quest_id)))
                    current["receipt"] = receipt
                    current["rejection_status"] = receipt.get("status")
                current.update(status="failed", ended_at=_now(), error=f"{type(exc).__name__}: {exc}")
                record["status"] = "failed"
                state["active_round"] = None
                self._save(state, "optimization_round_failed", {"round": index, "error": current["error"]})
            return
        with self._lock:
            state = self._read_state(quest_id)
            record = next(item for item in state["rounds"] if item.get("index") == index)
            current = record["attempts"][-1]
            current["result_dir"] = str((attempt_dir / "result").relative_to(self._quest_dir(quest_id)))
            current["receipt"] = receipt
            current["ended_at"] = _now()
            state["active_round"] = None
            if receipt.get("status") == "pass":
                current["status"] = "promoted"
                record["status"] = "promoted"
                state["incumbent"] = {
                    "source": proposed["source"],
                    "revision": proposed["revision"],
                    "promoted_round": index,
                    "promoted_attempt": current["attempt_id"],
                    "qualification_receipt": receipt,
                }
                self._save(state, "candidate_promoted", {
                    "round": index, "revision": proposed["revision"],
                    "speedup": receipt.get("summary", {}).get("median_paired_speedup"),
                })
            else:
                current["status"] = "rejected"
                current["rejection_status"] = receipt.get("status", "failed")
                record["status"] = "rejected"
                self._save(state, "candidate_rejected", {
                    "round": index, "revision": proposed["revision"],
                    "receipt_status": receipt.get("status"),
                })

    def log(self, quest_id: str) -> str:
        directory = self._quest_dir(quest_id)
        files = [directory / "controller.log", directory / "deploy.log"]
        files.extend(directory.glob("goals/*/plan/*.log"))
        files.extend(directory.glob("attempts/*/proposal.log"))
        files.extend(directory.glob("attempts/*/result/pair_*/**/*.log"))
        modified = []
        for path in files:
            try:
                modified.append((path.stat().st_mtime_ns, path))
            except OSError:
                continue
        chunks = []
        remaining = 24000
        for _, path in sorted(modified, reverse=True):
            header = f"=== {path.relative_to(directory)} ===\n"
            available = remaining - len(header) - 2
            if available <= 0:
                break
            content = self._tail(path, limit=min(8192, available))[-available:]
            if content:
                chunks.append(header + content)
                remaining -= len(header) + len(content) + 2
        return "\n\n".join(reversed(chunks))

    def close(self) -> None:
        """Pause active work at its next durable checkpoint and wait for workers."""
        with self._lock:
            self._closing = True
            workers = list(self._workers.items())
            for quest_id, _worker in workers:
                try:
                    state = self._read_state(quest_id)
                except KeyError:
                    continue
                if state.get("status") in {"running", "pausing"}:
                    state["pause_requested"] = True
                    state["status"] = "pausing"
                    self._save(state, "shutdown_pause_requested")
        for _quest_id, worker in workers:
            worker.join()

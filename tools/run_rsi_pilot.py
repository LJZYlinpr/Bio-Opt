#!/usr/bin/env python3
"""Prepare or run an isolated G0/G1 comparison from a completed Studio quest.

The pilot starts from the incumbent available after the selected seed round.
It retains only earlier optimization history, reuses pinned input data and the
deployed environment read-only, and runs the two policy arms sequentially.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import time
from typing import Any


REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False, sort_keys=True) + "\n",
                    encoding="utf-8")


def digest(path: Path) -> str:
    value = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def validate_seed(seed: Path, protocol: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    state = read_json(seed / "quest.json")
    cutoff = protocol["seed_round"]
    if state.get("status") != "completed":
        raise ValueError("seed quest must be completed before the pilot is prepared")
    if len(state.get("rounds", [])) < cutoff:
        raise ValueError(f"seed quest has no completed round {cutoff}")
    selected_rounds = state["rounds"][:cutoff]
    if any(item.get("status") not in {"promoted", "rejected"} for item in selected_rounds):
        raise ValueError("every round through the cutoff must be promoted or rejected")
    promoted = [item for item in selected_rounds if item.get("status") == "promoted"]
    if not promoted:
        raise ValueError("the seed cutoff must have a promoted incumbent")
    incumbent_round = promoted[-1]
    incumbent_attempt = next((
        attempt for attempt in reversed(incumbent_round.get("attempts", []))
        if attempt.get("status") == "promoted"
    ), None)
    if incumbent_attempt is None:
        raise ValueError("the last promoted seed round has no promoted attempt")
    if incumbent_attempt.get("revision") != protocol.get("seed_revision"):
        raise ValueError("protocol seed revision does not match the promoted cutoff incumbent")
    receipt = incumbent_attempt.get("receipt") or {}
    if receipt.get("status") != "pass":
        raise ValueError("the cutoff incumbent must have a passing scientific verifier receipt")

    for item in selected_rounds:
        for attempt in item.get("attempts", []):
            if attempt.get("result_dir") and not (seed / attempt["result_dir"]).is_dir():
                raise ValueError(f"seed evidence is missing: {attempt['result_dir']}")

    for relative, expected in state["deployment"].get("input_sha256", {}).items():
        path = seed / relative
        if not path.is_file() or digest(path) != expected:
            raise ValueError(f"frozen seed input is missing or changed: {relative}")
    return state, incumbent_round, incumbent_attempt


def copy_evidence_logs(source: Path, destination: Path) -> None:
    """Copy only the verifier receipts and logs needed to reconstruct history."""
    for pair in sorted(source.glob("pair_*")):
        if not pair.is_dir():
            continue
        for name in ("baseline.log", "candidate.log", "validate.log"):
            original = pair / name
            if original.is_file():
                target = destination / pair.name / name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(original, target)
    receipt = source / "receipt.json"
    if receipt.is_file():
        shutil.copy2(receipt, destination / "receipt.json")


def copy_seed_state(seed: Path, arm_root: Path, protocol: dict[str, Any],
                    profile_summary: list[dict[str, Any]]) -> str:
    seed_state, incumbent_round, incumbent_attempt = validate_seed(seed, protocol)
    quest_id = seed_state["id"]
    quest = arm_root / "studio" / "quests" / quest_id
    if quest.exists() and any(quest.iterdir()):
        raise FileExistsError(f"refusing to overwrite an existing arm quest: {quest}")

    quest.mkdir(parents=True, exist_ok=True)
    (quest / "attempts").mkdir(exist_ok=True)
    deployment = deepcopy(seed_state["deployment"])
    deployment_name = Path(deployment["deployment_dir"]).name
    deployment_dir = quest / "deployments" / deployment_name
    deployment_dir.mkdir(parents=True, exist_ok=True)

    original_deployment = Path(seed_state["deployment"]["deployment_dir"])
    source_checkout = Path(seed_state["deployment"]["source"])
    destination_source = deployment_dir / "source"
    shutil.copytree(source_checkout, destination_source, symlinks=True)
    deployment["source"] = str(destination_source.resolve())
    deployment["deployment_dir"] = str(deployment_dir.resolve())

    # A task can use a single file inside the deployed data directory.
    data = Path(seed_state["deployment"]["data"]).relative_to(original_deployment)
    deployment["data"] = str(deployment_dir / data)
    for name in ("data", "adapter", "env"):
        original = original_deployment / name
        if original.exists():
            (deployment_dir / name).symlink_to(original, target_is_directory=True)
    if deployment.get("adapter"):
        deployment["adapter"] = str(deployment_dir / "adapter")
    # The deployed interpreter is an immutable path in the original task
    # environment. Keep its recorded location for this controlled replay.
    if deployment.get("setup_runtime"):
        deployment["setup_runtime"] = str(seed / ".bioopt-setup-runtime")
    if deployment.get("setup_log"):
        deployment["setup_log"] = str(quest / "deploy.log")

    source_attempt_dir = seed / incumbent_attempt["directory"] / "source"
    incumbent_dir_name = Path(incumbent_attempt["directory"]).name
    incumbent_source = quest / "attempts" / incumbent_dir_name / "source"
    incumbent_source.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source_attempt_dir, incumbent_source, symlinks=True)

    rounds = deepcopy(seed_state["rounds"][:protocol["seed_round"]])
    for round_state in rounds:
        for attempt in round_state.get("attempts", []):
            if attempt.get("source") == incumbent_attempt.get("source"):
                attempt["source"] = str(incumbent_source.resolve())
            if not attempt.get("result_dir"):
                continue
            evidence_dir = seed / attempt["result_dir"]
            branch_evidence = quest / attempt["result_dir"]
            copy_evidence_logs(evidence_dir, branch_evidence)

    incumbent = deepcopy(seed_state["incumbent"])
    incumbent["source"] = str(incumbent_source.resolve())
    incumbent["revision"] = incumbent_attempt["revision"]
    incumbent["promoted_round"] = incumbent_round["index"]
    incumbent["promoted_attempt"] = incumbent_attempt["attempt_id"]
    incumbent["qualification_receipt"] = deepcopy(incumbent_attempt["receipt"])

    config = deepcopy(seed_state["config"])
    config["rounds"] = protocol["seed_round"] + 1
    config["repeats"] = protocol["inter_ds_budget"]["paired_repeats"]
    config["min_speedup"] = protocol["inter_ds_budget"]["minimum_speedup"]
    config["timeout_seconds"] = protocol["inter_ds_budget"]["timeout_seconds"]

    arm_state = {
        "schema_version": seed_state.get("schema_version", 1),
        "id": quest_id,
        "config": config,
        "status": "interrupted",
        "created_at": seed_state["created_at"],
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "deployment": deployment,
        "baseline_qualification": deepcopy(seed_state["baseline_qualification"]),
        "incumbent": incumbent,
        "rounds": rounds,
        "active_round": None,
        "pause_requested": False,
        "error": "RSI pilot fork prepared at the protocol cutoff",
        "rsi_pilot": {
            "seed_quest": str(seed.resolve()),
            "seed_round": protocol["seed_round"],
            "profile_summary_sha256": hashlib.sha256(
                json.dumps(profile_summary, sort_keys=True, ensure_ascii=False).encode("utf-8")
            ).hexdigest(),
        },
    }
    write_json(quest / "quest.json", arm_state)
    (quest / "events.jsonl").write_text("", encoding="utf-8")
    return quest_id


def prepare_arms(pilot: Path, protocol: dict[str, Any], profile_summary: list[dict[str, Any]]) -> None:
    seed = Path(protocol["seed_quest"]).resolve(strict=True)
    for policy in protocol["order"]:
        arm_root = pilot / policy.lower()
        arm_root.mkdir(parents=True, exist_ok=True)
        existing = next((arm_root / "studio" / "quests").glob("*/quest.json"), None)
        if existing is not None:
            state = read_json(existing)
            identity = state.get("rsi_pilot") or {}
            profile_digest = hashlib.sha256(
                json.dumps(profile_summary, sort_keys=True, ensure_ascii=False).encode("utf-8")
            ).hexdigest()
            if (identity.get("seed_quest") != str(seed)
                    or identity.get("seed_round") != protocol["seed_round"]
                    or identity.get("profile_summary_sha256") != profile_digest):
                raise ValueError(f"existing {policy} arm has a different seed or profile identity")
            continue
        copy_seed_state(seed, arm_root, protocol, profile_summary)


def token_usage(log_path: Path) -> dict[str, int] | None:
    """Read explicit Codex turn-usage events when the CLI emits them."""
    latest = None
    if not log_path.is_file():
        return None
    for line in log_path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        if item.get("type") == "turn.completed" and isinstance(item.get("usage"), dict):
            usage = item["usage"]
            names = ("input_tokens", "cached_input_tokens", "output_tokens", "reasoning_output_tokens")
            if all(type(usage.get(name)) is int for name in names):
                latest = {name: usage[name] for name in names}
    return latest


def arm_summary(arm_root: Path, quest_id: str) -> dict[str, Any]:
    state = read_json(arm_root / "studio" / "quests" / quest_id / "quest.json")
    target = next((item for item in state["rounds"] if item.get("index") == protocol_cutoff(state)), None)
    attempt = (target or {}).get("attempts", [])[-1:] or []
    attempt = attempt[0] if attempt else {}
    receipt = attempt.get("receipt") or {}
    benchmark_seconds = sum(
        run.get("elapsed_seconds", 0.0)
        for pair in receipt.get("pairs", [])
        if not pair.get("warmup")
        for run in pair.get("runs", {}).values()
        if isinstance(run, dict)
    )
    proposal_log = arm_root / "studio" / "quests" / quest_id / attempt.get("directory", "") / "proposal.log"
    return {
        "arm": arm_root.name.upper(),
        "quest_status": state.get("status"),
        "round_status": (target or {}).get("status"),
        "attempt_status": attempt.get("status"),
        "hypothesis": attempt.get("hypothesis"),
        "policy_version": attempt.get("policy_version"),
        "policy_triggered": attempt.get("policy_triggered"),
        "policy_trigger_evidence": attempt.get("policy_trigger_evidence"),
        "receipt_status": receipt.get("status"),
        "summary": receipt.get("summary"),
        "benchmark_seconds": benchmark_seconds,
        "attempt_seconds": elapsed_attempt_seconds(attempt),
        "token_usage": token_usage(proposal_log),
        "error": attempt.get("error") or state.get("error"),
        "quest_path": str((arm_root / "studio" / "quests" / quest_id).resolve()),
    }


def protocol_cutoff(state: dict[str, Any]) -> int:
    return int((state.get("rsi_pilot") or {}).get("seed_round", 0)) + 1


def elapsed_attempt_seconds(attempt: dict[str, Any]) -> float | None:
    started, ended = attempt.get("started_at"), attempt.get("ended_at")
    if not started or not ended:
        return None
    try:
        return (datetime.fromisoformat(ended) - datetime.fromisoformat(started)).total_seconds()
    except (TypeError, ValueError):
        return None


def run_arm(pilot: Path, policy: str, protocol: dict[str, Any],
            profile_summary: list[dict[str, Any]], codex: str) -> dict[str, Any]:
    from bioopt.studio.controller import Controller
    from bioopt.studio.presets import builtins
    from bioopt.studio.runner import Runner

    arm_root = pilot / policy.lower()
    arm_state_path = next((arm_root / "studio" / "quests").glob("*/quest.json"), None)
    if arm_state_path is None:
        raise FileNotFoundError(f"missing prepared quest for {policy}")
    state = read_json(arm_state_path)
    quest_id = state["id"]
    runner = Runner(codex=codex, model=protocol["base_model"], presets=builtins(),
                    policy_version=policy, profile_summary=profile_summary)
    controller = Controller(arm_root / "studio", runner)
    start = time.monotonic()
    try:
        if state.get("status") != "completed":
            controller.action(quest_id, "resume")
        else:
            result = arm_summary(arm_root, quest_id)
            result["arm_wall_seconds"] = 0.0
            return result
        print(f"{policy}: started quest {quest_id}", flush=True)
        while True:
            state = controller.get(quest_id)
            if state["status"] not in {"running", "pausing", "deploying"}:
                break
            time.sleep(2)
        result = arm_summary(arm_root, quest_id)
        result["arm_wall_seconds"] = time.monotonic() - start
        print(json.dumps(result, ensure_ascii=False, sort_keys=True), flush=True)
        return result
    finally:
        controller.close()


def load_profile(path: Path) -> list[dict[str, Any]]:
    value = read_json(path)
    if not isinstance(value, list):
        raise ValueError("profile summary must be a JSON array")
    from bioopt.studio.policy import normalize_profile_summary

    normalized = normalize_profile_summary(value)
    if not normalized:
        raise ValueError("the RSI pilot requires at least one profiler entry")
    return normalized


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pilot", type=Path, required=True, help="directory containing protocol.json")
    parser.add_argument("--profile", type=Path, help="validated profiler summary JSON")
    parser.add_argument("--codex", type=str, help="Codex wrapper executable for isolated inference")
    parser.add_argument("--execute", action="store_true", help="run the prepared G0/G1 benchmark arms")
    args = parser.parse_args()

    pilot = args.pilot.expanduser().resolve(strict=True)
    protocol = read_json(pilot / "protocol.json")
    profile_path = (args.profile or (pilot / "profile" / "shared-evidence.json")).expanduser().resolve(strict=True)
    profile_summary = load_profile(profile_path)
    seed = Path(protocol["seed_quest"]).resolve(strict=True)
    for policy in protocol["order"]:
        if policy not in {"G0", "G1"}:
            raise ValueError("protocol order must contain only G0 and G1")
    if set(protocol["order"]) != {"G0", "G1"}:
        raise ValueError("protocol must run both G0 and G1 exactly once")
    physical_gpu = protocol.get("physical_gpu_index")
    if type(physical_gpu) is int and physical_gpu >= 0:
        os.environ["CUDA_DEVICE_ORDER"] = "PCI_BUS_ID"
        os.environ["CUDA_VISIBLE_DEVICES"] = str(physical_gpu)
    threads = protocol["inter_ds_budget"]["threads"]
    for key in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS",
                "NUMEXPR_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
        os.environ[key] = str(threads)

    if not args.execute:
        prepare_arms(pilot, protocol, profile_summary)
        print("Prepared isolated G0/G1 forks. No optimization jobs were started.")
        return

    codex = args.codex or str(pilot / "pilot-codex")
    if not Path(codex).is_file() or not os.access(codex, os.X_OK):
        raise ValueError(f"Codex wrapper is missing or not executable: {codex}")
    for policy in protocol["order"]:
        arm_root = pilot / policy.lower()
        if not next((arm_root / "studio" / "quests").glob("*/quest.json"), None):
            prepare_arms(pilot, protocol, profile_summary)
            break

    arms = []
    for policy in protocol["order"]:
        arms.append(run_arm(pilot, policy, protocol, profile_summary, codex))
    result = {
        "schema_version": "1.0",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "protocol": str((pilot / "protocol.json").resolve()),
        "profile_summary": str(profile_path),
        "profile_summary_sha256": hashlib.sha256(profile_path.read_bytes()).hexdigest(),
        "source_quest": str(seed),
        "arms": arms,
        "interpretation": "Single seed and one algorithm family. Development pilot only, not a transfer estimate.",
    }
    write_json(pilot / "comparison.json", result)
    print(json.dumps(result, indent=2, ensure_ascii=False, sort_keys=True), flush=True)


if __name__ == "__main__":
    main()

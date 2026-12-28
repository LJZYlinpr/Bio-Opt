"""One local campaign per frozen task and policy. Never publish or edit the formal archive."""
import fcntl
import hashlib
import json
from pathlib import Path
if __package__:
    from .evaluate import evaluate, frontier, policy
else:
    from evaluate import evaluate, frontier, policy


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def save(path, data):
    with path.open("x", encoding="utf8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False, allow_nan=False)
        f.write("\n")


def history(folder):
    return [read(p) for p in sorted(folder.glob("attempt-*/decision.json"))]


def trial(args):
    from bioopt.contracts import load_spec
    from bioopt.benchmark import run_benchmark
    from bioopt.execution import capture_environment
    if not args.hypothesis_id.strip() or not args.change.strip():
        raise ValueError("Record the hypothesis and change before launching a trial")
    spec = load_spec(args.task, args.candidate)
    config = policy(read(args.policy))
    folder = args.campaign.resolve()
    folder.mkdir(exist_ok=True, parents=True)
    with (folder/".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        frozen = dict(task_sha256=hashlib.sha256(args.task.read_bytes()).hexdigest(), policy=config,
                      workdir=str(args.workdir.resolve()), environment=capture_environment(spec.threads))
        manifest = folder/"campaign.json"
        if manifest.exists():
            if read(manifest) != frozen:
                raise ValueError("Task, policy or allocation changed. Start a separate campaign.")
        else:
            save(manifest, frozen)
        attempts = sorted(folder.glob("attempt-*"))
        if len(attempts) >= config["attempts"]:
            raise ValueError("Attempt budget exhausted")
        if any(not (d/"decision.json").is_file() for d in attempts):
            raise ValueError("An interrupted attempt needs review. Preserve it before resuming.")
        past = history(folder)
        if any(r["candidate"] == spec.candidate_id for r in past):
            raise ValueError("Use a unique candidate ID for each attempt")
        dest = folder / f"attempt-{len(attempts)+1:05d}"
        dest.mkdir()
        save(dest/"proposal.json", dict(hypothesis_id=args.hypothesis_id, change=args.change,
                                      candidate=spec.candidate_id, hashes=spec.manifest_sha256))
        for name in ("task", "candidate"):
            (dest/(name+".json")).write_bytes(getattr(args, name).read_bytes())
        try:
            receipt = run_benchmark(spec, dest/"measure", args.workdir)
            result = evaluate(receipt, config)
            receipt_path = dest/"measure/receipt.json"
            result["receipt"] = str(receipt_path)
            result["receipt_sha256"] = hashlib.sha256(receipt_path.read_bytes()).hexdigest()
            if result["decision"] == "review":
                result["prompt"] = "请确认实际负载的保真与性能。是否接受并保存至 BioOpt 私人记忆？也可补测、继续优化或放弃。"
        except (OSError, ValueError, RuntimeError) as exc:
            result = dict(candidate=spec.candidate_id, decision="defer", reason=str(exc),
                          status="runner_error", auto_accept=False, formal_tier=None, cost_evidence={})
        result.update(change=args.change, hypothesis_id=args.hypothesis_id,
                      remaining_attempts=config["attempts"]-len(attempts)-1)
        result["frontier_for_review"] = frontier(past+[result], config)
        save(dest/"decision.json", result)
        return result

#!/usr/bin/env python3
"""AO, an evidence assistant for BioOpt. start, trial and explicit engine calls can launch workloads."""
import argparse
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
if HERE.name == "scripts" and not (HERE / "bioopt/cli.py").exists() and len(HERE.parents) >= 3:
    sys.path.insert(1, str(HERE.parents[2]/"src"))

if __package__:
    from . import archive
    from .diagnose import diagnose, ledger
    from .evaluate import evaluate, METRICS
    from .rank_candidates import rank
    from .retrieve import library, search
else:
    import archive
    from diagnose import diagnose, ledger
    from evaluate import evaluate, METRICS
    from rank_candidates import rank
    from retrieve import library, search


def positive(text):
    v = int(text)
    if v < 1:
        raise argparse.ArgumentTypeError("Expected a positive integer")
    return v


def main(argv):
    if argv and argv[0] == "fc":
        from bioopt.fc import main as fc
        return fc(argv[1:])
    if argv and argv[0] == "engine":
        from bioopt.cli import main as engine
        return engine(argv[1:])
    if argv and argv[0] == "au":
        import subprocess
        return subprocess.call([sys.executable, str(HERE/"audit.py"), *argv[1:]])
    p = argparse.ArgumentParser(description=__doc__, epilog="Also: ao.py fc scan|plan|run|report ... or ao.py au scan|check ... or ao.py engine run|watch-report|benchmark ...")
    actions = p.add_subparsers(dest="action", required=True)
    init = actions.add_parser("init", help="Prepare a single-file task without execution")
    init.add_argument("--case", required=True)
    init.add_argument("--revision", required=True)
    init.add_argument("--input", action="append", required=True)
    init.add_argument("--result", required=True)
    init.add_argument("--workdir", type=Path, default=Path.cwd())
    init.add_argument("--threads", type=positive, default=1)
    init.add_argument("--repeats", type=positive, default=4)
    init.add_argument("--timeout", type=positive, default=300)
    init.add_argument("--out", type=Path, required=True)
    init.add_argument("command", nargs=argparse.REMAINDER)
    begin = actions.add_parser("start", aliases=["baseline"], help="Repeat and verify a trusted reference, collect Watch and scan AU")
    begin.add_argument("task", type=Path)
    begin.add_argument("--workdir", type=Path, default=Path.cwd())
    begin.add_argument("--source", type=Path, help="Source tree for AU (defaults to workdir)")
    begin.add_argument("--query", default="", help="Optional bottleneck or mechanism terms")
    begin.add_argument("--out", type=Path, required=True)
    confirm = actions.add_parser("accept", help="Save a user-confirmed passing attempt privately")
    confirm.add_argument("attempt", type=Path)
    confirm.add_argument("--condition", required=True, help="Applicability and limits")
    confirm.add_argument("--origin", choices=("agent", "expert"), default="agent")
    confirm.add_argument("--confirm", action="store_true", help="User explicitly accepted the result")
    actions.add_parser("memory", help="List user-confirmed BioOpt experiences")
    public = actions.add_parser("contribute", help="Create an offline pending proposal only")
    public.add_argument("id")
    public.add_argument("--public", type=Path, required=True, help="Reviewed public metadata JSON")
    public.add_argument("--out", type=Path, required=True, help="Draft root, normally outside version control")
    for name in ("diagnose", "plan", "retrieve", "trial", "evaluate", "history"):
        cmd = actions.add_parser(name)
        if name != "trial":
            cmd.add_argument("--out", type=Path, help="New JSON file, default stdout")
        if name in {"plan", "diagnose"}:
            cmd.add_argument("report", type=Path)
            cmd.add_argument("--window", help="Exact parent stage name. Children use parent/name.")
        if name == "plan":
            cmd.add_argument("--objective", choices=METRICS)
            cmd.add_argument("--au", type=Path, required=True, help="AU ledger directory")
            cmd.add_argument("--budget", type=positive, required=True, help="Planning cost units")
        if name == "retrieve":
            cmd.add_argument("query")
            cmd.add_argument("--limit", type=positive, default=5)
        if name in {"trial", "evaluate"}:
            cmd.add_argument("--policy", type=Path, required=True)
        if name == "trial":
            cmd.add_argument("--task", type=Path, required=True)
            cmd.add_argument("--candidate", type=Path, required=True)
            cmd.add_argument("--workdir", type=Path, default=Path.cwd())
            cmd.add_argument("--hypothesis-id", required=True)
            cmd.add_argument("--change", required=True)
        if name in {"plan", "retrieve", "trial", "history"}:
            cmd.add_argument("--campaign", type=Path, required=name in {"trial", "history"})
        if name == "evaluate":
            cmd.add_argument("receipt", type=Path)
    a = p.parse_args(argv)
    if a.action == "init":
        if __package__:
            from .onboard import initialize
        else:
            from onboard import initialize
        print(json.dumps(initialize(a)))
        return 0
    if a.action in {"start", "baseline"}:
        if __package__:
            from .onboard import start
        else:
            from onboard import start
        result = start(a)
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0 if result["status"] == "pass" else 1
    if a.action in {"accept", "memory", "contribute"}:
        if __package__:
            from . import experience
        else:
            import experience
        if a.action == "accept":
            result = experience.accept(a)
        elif a.action == "memory":
            result = list(experience.records())
        else:
            result = experience.contribute(a)
        print(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False))
        return 0
    if a.action in {"retrieve", "plan", "history"}:
        if a.campaign and not (a.campaign/"campaign.json").exists():
            raise ValueError("Campaign not found")
        previous = archive.history(a.campaign) if a.campaign else []
        if a.action == "history":
            return emit(a, previous)
        rows = library()
        for h in previous:
            rows.append(dict(tier="failure" if h["decision"]=="reject" else "local_"+h["decision"],
                             id=h["candidate"], title=h["change"], source=h.get("receipt"),
                             signal=h["reason"], scope="Local experiment, no formal tier"))
        if a.action == "retrieve":
            return emit(a, search(rows, a.query, a.limit))
    if a.action in {"plan", "diagnose"}:
        result = diagnose(archive.read(a.report), a.window)
        if a.action == "plan":
            audit = ledger(a.au)
            result["au"] = {k:v for k,v in audit.items() if k != "opportunities"}
            objective, attempts = a.objective or "wall_s", None
            if a.campaign:
                policy = archive.read(a.campaign/"campaign.json")["policy"]
                if a.objective and a.objective != policy["objective"]:
                    raise ValueError("Objective differs from the frozen campaign")
                objective = policy["objective"]
                attempts = policy["attempts"] - len(list(a.campaign.glob("attempt-*")))
                if attempts < 0 or len(previous) != policy["attempts"] - attempts:
                    raise ValueError("Reconcile incomplete campaign attempts before planning")
            result["plan"] = rank(result, audit, rows, a.budget, previous, objective, attempts)
    elif a.action == "evaluate":
        result = evaluate(archive.read(a.receipt), archive.read(a.policy))
    elif a.action == "trial":
        result = archive.trial(a)
    return emit(a, result)


def emit(args, result):
    if getattr(args, "out", None):
        archive.save(args.out, result)
    else:
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    if args.action in {"trial", "evaluate"}:
        return {"review": 0, "defer": 2, "reject": 3}[result["decision"]]
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (KeyError, TypeError, ValueError, OSError, AttributeError, ImportError, IndexError) as exc:
        sys.exit(f"AO: {exc}")

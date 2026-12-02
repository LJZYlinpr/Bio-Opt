"""Command-line access to the BioOpt benchmark engine."""
import argparse
import json
import os
from pathlib import Path
import sys

from .benchmark import run_benchmark
from .contracts import load_spec
from .execution import capture_environment, run_command


def _manifest_arguments(parser):
    parser.add_argument("manifest", type=Path, help="Task JSON, or an existing combined manifest")
    parser.add_argument("--candidate", type=Path, help="Candidate JSON for a versioned task")


def _execution_arguments(parser):
    parser.add_argument("--out", type=Path, required=True, help="A new evidence directory")
    parser.add_argument("--workdir", type=Path, default=Path.cwd(), help="Working directory for commands and inputs")
    parser.add_argument("--no-monitor", action="store_true", help="Run without automatic resource monitoring")


def _benchmark_arguments(parser):
    _manifest_arguments(parser)
    _execution_arguments(parser)


def _benchmark(parser, args, *, quiet=False):
    try:
        spec = load_spec(args.manifest, args.candidate)
        receipt = run_benchmark(spec, args.out, args.workdir, monitor=not args.no_monitor)
    except (OSError, ValueError, TypeError, OverflowError) as exc:
        parser.error(str(exc))
    except KeyboardInterrupt:
        print("Benchmark interrupted.", file=sys.stderr)
        return 130
    if not quiet:
        print(json.dumps({"status": receipt["status"], "receipt": str(args.out.resolve() / "receipt.json")}))
    return 0 if receipt["status"] == "pass" else 1


def _run(parser, args):
    argv = args.argv[1:] if args.argv[:1] == ["--"] else args.argv
    if not argv:
        parser.error("run requires a command after --")
    if args.timeout is not None and args.timeout <= 0:
        parser.error("--timeout must be a positive number of seconds")
    try:
        out = args.out.resolve()
        workdir = args.workdir.resolve(strict=True)
        if not workdir.is_dir():
            raise ValueError(f"workdir must be a directory: {workdir}")
        environment = capture_environment(args.threads)
        out.mkdir(parents=True, exist_ok=False)
        receipt_path = out / "run.json"
        receipt = {"argv": argv, "workdir": str(workdir), "environment": environment,
                   "log": str(out / "task.log"), "timeout_seconds": args.timeout}
        try:
            receipt.update(run_command(argv, out / "task.log", workdir,
                                       {**os.environ, **environment["threads"]}, args.timeout,
                                       monitor=not args.no_monitor))
        except KeyboardInterrupt:
            receipt["status"] = "interrupted"
        receipt_path.write_text(json.dumps(receipt, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    status = receipt["status"]
    print(json.dumps({"status": status, "receipt": str(receipt_path)}))
    if isinstance(status, int):
        return status if status >= 0 else 128 - status
    return {"timeout": 124, "interrupted": 130}.get(status, 1)


def legacy_main(argv=None):
    parser = argparse.ArgumentParser(description="Run resource-matched command pairs.")
    _benchmark_arguments(parser)
    return _benchmark(parser, parser.parse_args(argv), quiet=True)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="bioopt", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    _manifest_arguments(commands.add_parser("check", help="Parse and check the manifest structure"))
    _benchmark_arguments(commands.add_parser("benchmark", help="Execute and verify a paired benchmark"))
    task = commands.add_parser("run", help="Execute one workload with resource monitoring")
    _execution_arguments(task)
    task.add_argument("--threads", type=int, help="Thread budget for numerical libraries")
    task.add_argument("--timeout", type=int, help="Optional workload timeout in seconds")
    task.add_argument("argv", nargs=argparse.REMAINDER, help="Workload argv after --")
    args = parser.parse_args(argv)
    if args.command == "benchmark":
        return _benchmark(parser, args)
    if args.command == "run":
        return _run(task, args)
    try:
        spec = load_spec(args.manifest, args.candidate)
    except (OSError, ValueError, TypeError, OverflowError) as exc:
        parser.error(str(exc))
    print(json.dumps({"case_id": spec.case_id, "candidate_id": spec.candidate_id,
                      "manifest_sha256": dict(spec.manifest_sha256)}, indent=2))
    return 0

"""Command-line access to the BioOpt benchmark engine."""
import argparse
import json
from pathlib import Path
import sys

from .benchmark import run_benchmark
from .contracts import load_spec


def _manifest_arguments(parser):
    parser.add_argument("manifest", type=Path, help="Task JSON, or an existing combined manifest")
    parser.add_argument("--candidate", type=Path, help="Candidate JSON for a versioned task")


def _benchmark_arguments(parser):
    _manifest_arguments(parser)
    parser.add_argument("--out", type=Path, required=True, help="A new evidence directory")
    parser.add_argument("--workdir", type=Path, default=Path.cwd(), help="Working directory for commands and inputs")


def _benchmark(parser, args, *, quiet=False):
    try:
        spec = load_spec(args.manifest, args.candidate)
        receipt = run_benchmark(spec, args.out, args.workdir)
    except (OSError, ValueError, TypeError, OverflowError) as exc:
        parser.error(str(exc))
    except KeyboardInterrupt:
        print("Benchmark interrupted.", file=sys.stderr)
        return 130
    if not quiet:
        print(json.dumps({"status": receipt["status"], "receipt": str(args.out.resolve() / "receipt.json")}))
    return 0 if receipt["status"] == "pass" else 1


def legacy_main(argv=None):
    parser = argparse.ArgumentParser(description="Run resource-matched command pairs.")
    _benchmark_arguments(parser)
    return _benchmark(parser, parser.parse_args(argv), quiet=True)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="bioopt", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    _manifest_arguments(commands.add_parser("check", help="Parse and check the manifest structure"))
    _benchmark_arguments(commands.add_parser("benchmark", help="Execute and verify a paired benchmark"))
    studio = commands.add_parser("studio", help="Open the local optimization workspace")
    studio.add_argument("--data-dir", type=Path, default=Path("runs/studio"))
    studio.add_argument("--port", type=int, default=21880)
    studio.add_argument("--codex", default="codex", help="Codex CLI executable")
    studio.add_argument("--model", help="Model override for the Codex CLI")
    args = parser.parse_args(argv)
    if args.command == "studio":
        from .studio.server import serve

        if not 1 <= args.port <= 65535:
            studio.error("port must be in the range 1 to 65535")
        try:
            serve(args.port, args.data_dir, args.codex, args.model)
        except (OSError, ValueError, RuntimeError) as exc:
            studio.error(str(exc))
        return 0
    if args.command == "benchmark":
        return _benchmark(parser, args)
    try:
        spec = load_spec(args.manifest, args.candidate)
    except (OSError, ValueError, TypeError, OverflowError) as exc:
        parser.error(str(exc))
    print(json.dumps({"case_id": spec.case_id, "candidate_id": spec.candidate_id,
                      "manifest_sha256": dict(spec.manifest_sha256)}, indent=2))
    return 0

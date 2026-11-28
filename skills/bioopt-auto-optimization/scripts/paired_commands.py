#!/usr/bin/env python3
"""Run paired benchmarks using the shared BioOpt engine."""
from pathlib import Path
import sys


def main():
    scripts = Path(__file__).resolve().parent
    candidates = [scripts]
    if len(scripts.parents) >= 3:
        candidates.append(scripts.parents[2] / "src")
    for directory in candidates:
        if (directory / "bioopt" / "cli.py").is_file():
            sys.path.insert(0, str(directory))
            break
    try:
        from bioopt.cli import legacy_main
    except ModuleNotFoundError as exc:
        if exc.name not in {"bioopt", "bioopt.cli"}:
            raise
        sys.exit("BioOpt engine missing. Use the packaged .skill or install BioOpt from the repository.")
    return legacy_main()


if __name__ == "__main__":
    raise SystemExit(main())

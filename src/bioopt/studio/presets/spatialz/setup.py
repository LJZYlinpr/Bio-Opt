"""Provision a pinned Python 3.10 CUDA environment for the SpatialZ preset."""

import argparse
from pathlib import Path
import shutil
import subprocess


ADAPTER = Path(__file__).resolve().parent


def run(command):
    print("+", " ".join(map(str, command)), flush=True)
    subprocess.run(list(map(str, command)), check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("venv", type=Path)
    args = parser.parse_args()

    source = args.source.resolve(strict=True)
    requirements = source / "requirements.txt"
    entrypoint = source / "SpatialZ.py"
    if not requirements.is_file() or not entrypoint.is_file():
        parser.error("source must be the pinned SpatialZ repository root")
    uv = shutil.which("uv")
    if not uv:
        parser.error("uv is required to provision the pinned Python 3.10 environment")

    venv = args.venv.resolve()
    python = venv / "bin" / "python"
    if python.exists():
        raise SystemExit(f"refusing to replace an existing environment: {venv}")
    run([uv, "venv", "--python", "3.10", venv])
    run([
        uv,
        "pip",
        "install",
        "--python",
        python,
        "--no-deps",
        "--requirement",
        ADAPTER / "requirements.lock",
    ])
    run([python, ADAPTER / "smoke.py", entrypoint])


if __name__ == "__main__":
    main()

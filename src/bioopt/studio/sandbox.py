"""Run benchmark commands with read-only inputs and isolated writable outputs."""
import argparse
import os
from pathlib import Path
import shutil
import sys


_SENSITIVE_DIRS = (".codex", ".ssh", ".aws", ".gnupg", ".config", ".kube", ".cache", ".docker")
_RUNTIME_ENV = {
    "HOME", "PATH", "LANG", "TZ", "LD_LIBRARY_PATH", "PYTHONPATH", "PYTHONUNBUFFERED",
    "CUDA_DEVICE_ORDER", "CUDA_VISIBLE_DEVICES", "NVIDIA_VISIBLE_DEVICES", "ROCR_VISIBLE_DEVICES",
    "OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS", "NUMEXPR_NUM_THREADS",
    "VECLIB_MAXIMUM_THREADS", "SLURM_JOB_ID", "SLURM_STEP_ID",
}


def evaluation_command(argv, *, output=None, protected=(), cwd=None):
    command = [sys.executable, str(Path(__file__).resolve())]
    if output:
        command.extend(("--output", str(output)))
    if cwd:
        command.extend(("--cwd", str(cwd)))
    for path in protected:
        command.extend(("--hide", str(path)))
    return [*command, "--", *argv]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--cwd", default=os.getcwd(), type=Path)
    parser.add_argument("--hide", action="append", default=[], type=Path)
    parser.add_argument("argv", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    argv = args.argv[1:] if args.argv[:1] == ["--"] else args.argv
    bubblewrap = shutil.which("bwrap")
    if not bubblewrap:
        parser.error("bubblewrap (bwrap) is required for Studio benchmark execution")
    if not argv:
        parser.error("missing benchmark command")
    cwd = args.cwd.resolve(strict=True)
    # Use a private temporary directory without shadowing paths under host /tmp.
    tmp = "/dev/shm"
    command = [bubblewrap, "--unshare-user", "--unshare-pid", "--unshare-ipc", "--unshare-net",
               "--die-with-parent", "--ro-bind", "/", "/", "--proc", "/proc", "--dev", "/dev"]
    for node in sorted(Path("/dev").glob("nvidia*")):
        command.extend(("--dev-bind", str(node), str(node)))
    for node in (Path("/dev/dri"), Path("/dev/kfd")):
        if node.exists():
            command.extend(("--dev-bind", str(node), str(node)))
    command.extend(("--tmpfs", tmp))
    private = [Path.home() / name for name in _SENSITIVE_DIRS]
    if os.environ.get("CODEX_HOME"):
        private.append(Path(os.environ["CODEX_HOME"]))
    hidden = set()
    for path in [*private, *args.hide]:
        if path.is_dir():
            target = path.resolve()
            if target != Path("/") and target != cwd and target not in cwd.parents:
                hidden.add(target)
    for target in sorted(hidden, key=lambda path: len(path.parts)):
        if any(parent in hidden for parent in target.parents):
            continue
        command.extend(("--tmpfs", str(target)))
    if args.output:
        output = args.output.resolve(strict=True)
        if not output.is_dir() or output == Path("/"):
            parser.error("benchmark output must be an existing directory")
        if any(path == output or path in output.parents for path in hidden):
            parser.error("sandbox output overlaps a protected directory")
        command.extend(("--bind", str(output), str(output)))
    env = {key: value for key, value in os.environ.items() if key in _RUNTIME_ENV or key.startswith("LC_")}
    # This module can also be invoked from a source checkout with no installed wheel.
    package_root = str(Path(__file__).resolve().parents[2])
    env["PYTHONPATH"] = os.pathsep.join(filter(None, (package_root, env.get("PYTHONPATH"))))
    env.update(TMPDIR=tmp, XDG_CACHE_HOME=tmp, XDG_RUNTIME_DIR=tmp,
               MPLCONFIGDIR=f"{tmp}/matplotlib", PYTHONDONTWRITEBYTECODE="1")
    os.execve(bubblewrap, [*command, "--chdir", str(cwd), "--", *argv], env)


if __name__ == "__main__":
    main()

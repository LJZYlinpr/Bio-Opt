"""Local Linux command execution inside an existing compute allocation."""
import os
from pathlib import Path
import platform
import signal
import subprocess
import threading
import time


THREAD_VARIABLES = (
    "OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS",
    "NUMEXPR_NUM_THREADS", "VECLIB_MAXIMUM_THREADS",
)


def capture_environment(threads: int | None) -> dict:
    if not hasattr(os, "sched_getaffinity") or not hasattr(os, "wait4"):
        raise ValueError("benchmark execution requires Linux CPU affinity and wait4")
    cpu_ids = sorted(os.sched_getaffinity(0))
    threads = len(cpu_ids) if threads is None else threads
    if not 1 <= threads <= len(cpu_ids):
        raise ValueError(f"threads must fit the {len(cpu_ids)} CPU affinity slots")
    return {
        "host": platform.node(),
        "platform": platform.platform(),
        "cpu_ids": cpu_ids,
        "threads": dict.fromkeys(THREAD_VARIABLES, str(threads)),
        "slurm_job": os.environ.get("SLURM_JOB_ID"),
        "slurm_step": os.environ.get("SLURM_STEP_ID"),
        "cuda_visible_devices": os.environ.get("CUDA_VISIBLE_DEVICES"),
    }


def run_command(argv: list[str], log_path: Path, workdir: Path, env: dict, timeout: int) -> dict:
    start = time.monotonic()
    timed_out = threading.Event()
    with log_path.open("wb") as log:
        try:
            proc = subprocess.Popen(
                argv, cwd=workdir, stdout=log, stderr=subprocess.STDOUT,
                env=env, start_new_session=True,
            )
        except (OSError, ValueError) as exc:
            log.write(f"{exc}\n".encode())
            return {"status": "spawn_failed", "elapsed_seconds": None, "peak_rss_kib": None}

        def kill_process_group():
            try:
                os.killpg(proc.pid, signal.SIGKILL)
                return True
            except ProcessLookupError:
                return False

        def on_timeout():
            if kill_process_group():
                timed_out.set()

        timer = threading.Timer(timeout, on_timeout)
        timer.start()
        try:
            try:
                _, status, usage = os.wait4(proc.pid, 0)
            except BaseException:
                kill_process_group()
                proc.wait()
                raise
            proc.returncode = os.waitstatus_to_exitcode(status)
        finally:
            timer.cancel()
            timer.join()
    return {
        "elapsed_seconds": time.monotonic() - start,
        "peak_rss_kib": usage.ru_maxrss,
        "status": "timeout" if timed_out.is_set() else proc.returncode,
    }

"""Local Linux command execution inside an existing compute allocation."""
import os
from pathlib import Path
import platform
import signal
import subprocess
import sys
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


def _start_watch(pid: int, log_path: Path):
    import pwd

    resource_log = log_path.with_suffix(".resources.jsonl")
    error_log = log_path.with_suffix(".monitor.log")
    report = {
        "pid": pid, "interval_seconds": 0.5, "log": str(resource_log.resolve()),
        "diagnostics": str(error_log.resolve()), "status": "unavailable",
    }
    try:
        with error_log.open("wb") as errors:
            watcher = subprocess.Popen(
                [sys.executable, str(Path(__file__).with_name("monitor.py").resolve()),
                 "--user", pwd.getpwuid(os.getuid()).pw_name, "--pid", str(pid),
                 "--until-exit", "--interval", "0.5", "--top", "0", "--threads", "0",
                 "--log", report["log"]],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=errors,
                start_new_session=True,
            )
    except (OSError, KeyError) as exc:
        report["error"] = str(exc)
        return None, report
    return watcher, report


def _finish_watch(watcher, report):
    if watcher is None:
        return
    stopped = False
    try:
        watcher.wait(timeout=2)
    except (subprocess.TimeoutExpired, KeyboardInterrupt) as exc:
        stopped = True
        try:
            os.killpg(watcher.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            watcher.wait(timeout=1)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(watcher.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            watcher.wait()
        if isinstance(exc, KeyboardInterrupt):
            raise
    try:
        has_samples = Path(report["log"]).stat().st_size > 0
    except OSError:
        has_samples = False
    if not has_samples:
        report["status"] = "no_samples"
    else:
        report["status"] = "partial" if stopped or watcher.returncode else "complete"
    report["exit_code"] = watcher.returncode


def run_command(argv: list[str], log_path: Path, workdir: Path, env: dict, timeout: int | None,
                *, monitor: bool = True) -> dict:
    stages_path = log_path.with_suffix(".stages.jsonl").resolve()
    if monitor:
        env = {**env, "BIOOPT_WATCH_STAGES": str(stages_path)}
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

        timer = threading.Timer(timeout, on_timeout) if timeout is not None else None
        if timer is not None:
            timer.start()
        watcher, resources = None, None
        try:
            try:
                if monitor:
                    watcher, resources = _start_watch(proc.pid, log_path)
                _, status, usage = os.wait4(proc.pid, 0)
            except BaseException:
                kill_process_group()
                proc.wait()
                raise
            elapsed = time.monotonic() - start
            proc.returncode = os.waitstatus_to_exitcode(status)
        finally:
            if timer is not None:
                timer.cancel()
                timer.join()
            if resources is not None:
                _finish_watch(watcher, resources)
    result = {
        "elapsed_seconds": elapsed,
        "peak_rss_kib": usage.ru_maxrss,
        "status": "timeout" if timed_out.is_set() else proc.returncode,
    }
    if resources is not None:
        if resources.get("status") in ("complete", "partial"):
            try:
                from .watch_report import write_summary
                write_summary(resources, stages_path)
            except Exception as exc:
                # Monitoring failures must not change the command's exit status.
                resources["summary_error"] = str(exc)
        result["resources"] = resources
    return result

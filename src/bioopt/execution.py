"""Local Linux command execution inside an existing compute allocation."""
import math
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


def _watch_options(env):
    mode = env.get("BIOOPT_WATCH_DEVICE_MODE", "auto")
    if mode not in ("auto", "cpu", "process-cpu"):
        raise ValueError("BIOOPT_WATCH_DEVICE_MODE must be auto, cpu or process-cpu")
    if mode in ("cpu", "process-cpu") and env.get("CUDA_VISIBLE_DEVICES") != "":
        raise ValueError("CPU observation requires explicit empty CUDA_VISIBLE_DEVICES in the command environment")
    raw = env.get("BIOOPT_WATCH_INTERVAL_SECONDS", "0.04" if mode == "process-cpu" else "0.5")
    try:
        interval = float(raw)
    except (TypeError, ValueError, OverflowError):
        interval = math.nan
    if not math.isfinite(interval) or not 0.001 <= interval < threading.TIMEOUT_MAX:
        raise ValueError("BIOOPT_WATCH_INTERVAL_SECONDS must be finite, at least 1 ms, "
                         "and below the platform timeout maximum")
    return mode, interval


def _wait4_usage(pid, usage, parent_peak):
    return {
        "source": "wait4", "pid": pid, "window": "whole process lifetime",
        "descendants": "unreaped or detached processes may be missing",
        "scope": "command and accounted-for reaped descendants; excludes sibling observer",
        "user_seconds": usage.ru_utime, "system_seconds": usage.ru_stime,
        "input_blocks": usage.ru_inblock, "output_blocks": usage.ru_oublock,
        "block_unit": "Linux 512-byte accounting units; not logical bytes or device attribution",
        "maxrss_kib": usage.ru_maxrss, "launcher_peak_before_spawn_kib": parent_peak,
        "maxrss_scope": "kernel high-water may reflect launcher inheritance or a reaped child; not PSS or simultaneous tree RSS",
    }


def _start_watch(pid: int, log_path: Path, mode="auto", interval=0.5):
    import pwd

    resource_log = log_path.with_suffix(".resources.jsonl")
    error_log = log_path.with_suffix(".monitor.log")
    report = {
        "pid": pid, "interval_seconds": interval, "device_mode": mode,
        "gpu_poll_requested": mode == "auto",
        "gpu_vram_observation": "requested" if mode == "auto" else "skipped_by_request",
        "device_sharing": "unknown", "log": str(resource_log.resolve()),
        "diagnostics": str(error_log.resolve()), "status": "unavailable",
    }
    try:
        with error_log.open("wb") as errors:
            watcher = subprocess.Popen(
                [sys.executable, str(Path(__file__).with_name("monitor.py").resolve()),
                 "--user", pwd.getpwuid(os.getuid()).pw_name, "--pid", str(pid),
                 "--until-exit", "--interval", str(interval), "--top", "0", "--threads", "0",
                 "--log", report["log"]],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=errors,
                env={**os.environ, "_BIOOPT_WATCH_SKIP_GPU_PID": str(pid) if mode == "cpu" else ""},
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
        mode, interval = _watch_options(env)
        env = {**env, "BIOOPT_WATCH_STAGES": str(stages_path)}
    process_import_error = None
    if monitor and mode == "process-cpu":
        try:
            from .probe import start_probe, stop_probe
        except (ImportError, OSError) as err:
            process_import_error = type(err).__name__
    import resource
    parent_peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    wall_start = time.time()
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
        elapsed = None
        watcher, resources = None, None
        try:
            try:
                if monitor:
                    if mode == "process-cpu":
                        if process_import_error:
                            resources = dict(status="diagnostic_unavailable", device_mode=mode,
                                             error=process_import_error)
                        else:
                            watcher, resources = start_probe(proc.pid, log_path, mode, interval, start)
                    else:
                        watcher, resources = _start_watch(proc.pid, log_path, mode, interval)
                _, status, usage = os.wait4(proc.pid, 0)
            except BaseException:
                kill_process_group()
                proc.wait()
                raise
            elapsed = time.monotonic() - start
            wall_end = time.time()
            proc.returncode = os.waitstatus_to_exitcode(status)
        finally:
            if timer is not None:
                timer.cancel()
                timer.join()
            if resources is not None:
                if mode == "process-cpu":
                    if not process_import_error:
                        stop_probe(watcher, resources, elapsed)
                else:
                    _finish_watch(watcher, resources)
    result = {
        "elapsed_seconds": elapsed,
        "peak_rss_kib": usage.ru_maxrss,
        "wait4_usage": _wait4_usage(proc.pid, usage, parent_peak),
        "status": "timeout" if timed_out.is_set() else proc.returncode,
    }
    if resources is not None:
        resources["execution_bounds"] = {"start": wall_start, "end": wall_end, "elapsed_seconds": elapsed}
        if resources.get("status") in ("complete", "partial"):
            try:
                from .watch_report import write_summary
                write_summary(resources, stages_path)
            except Exception as exc:
                # Monitoring failures must not change the command's exit status.
                resources["summary_error"] = str(exc)
        result["resources"] = resources
    return result

"""Linux resource metadata. Missing counters are unknown, never implied zeros."""
from pathlib import Path
import os
import re


def _text(path):
    try:
        return path.read_text(errors="replace")
    except OSError:
        return ""


def _number(path):
    raw = _text(path).strip()
    return int(raw) if raw.isdigit() else None


def limits(pid, root=Path("/sys/fs/cgroup"), proc=Path("/proc")):
    """Visible v2 ancestor caps for the pinned root, not a task reservation."""
    try:
        affinity = len(os.sched_getaffinity(pid))
    except (OSError, AttributeError):
        affinity = None
    result = dict(affinity_cpus=affinity, cpu_quota_cores=None, memory_limit_bytes=None,
                  memory_group_current_bytes=None, cpu_capacity_cores=affinity)
    group = next((line[3:] for line in _text(proc / str(pid) / "cgroup").splitlines()
                  if line.startswith("0::/")), None)
    if group is None or ".." in Path(group).parts:
        return result
    path = root / group.lstrip("/")
    while True:
        cpu = _text(path / "cpu.max").split()
        if len(cpu) == 2 and cpu[0].isdigit() and cpu[1].isdigit() and int(cpu[1]) > 0:
            cap = int(cpu[0]) / int(cpu[1])
            if result["cpu_quota_cores"] is None or cap < result["cpu_quota_cores"]:
                result["cpu_quota_cores"] = cap
                result["cpu_capacity_cores"] = min(affinity, cap) if affinity else cap
        mem = _number(path / "memory.max")
        if mem is not None and (result["memory_limit_bytes"] is None or mem < result["memory_limit_bytes"]):
            result.update(memory_limit_bytes=mem, memory_group_current_bytes=_number(path / "memory.current"))
        if path == root:
            return result
        path = path.parent


def wait_ns(path):
    data = _text(path / "schedstat").split()
    return int(data[1]) if len(data) >= 2 and data[1].isdigit() else None


def tcp_details(record):
    rtt = re.search(r"\brtt:([0-9]+(?:\.[0-9]+)?)/", record)
    retrans = re.search(r"\bretrans:\d+/(\d+)", record)
    return (float(rtt[1]) if rtt else None, int(retrans[1]) if retrans else None)


def nfs_counters(proc):
    for line in _text(proc / "net/rpc/nfs").splitlines():
        fields = line.split()
        if len(fields) >= 3 and fields[0] == "rpc" and all(v.isdigit() for v in fields[1:3]):
            return int(fields[1]), int(fields[2])
    return None


def disk_extra(current, old, elapsed):
    """Whole-device read/write completion time in ms and time-weighted queue depth."""
    result = dict(await_ms=None, queue_depth=None, iops=None)
    if old and elapsed and len(old) == len(current) == 6:
        ops, latency, weighted = (new - prev for new, prev in zip(current[3:], old[3:]))
        if min(ops, latency, weighted) >= 0:
            result.update(await_ms=latency / ops if ops else None, iops=ops / elapsed,
                          queue_depth=weighted / (1000 * elapsed))
    return result

#!/usr/bin/env python3
"""Live Linux resource monitor for a project or a user."""

from __future__ import annotations

import argparse
from collections import defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
import csv
import curses
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import pwd
import re
import shutil
import socket
import subprocess
import sys
import time
from typing import NamedTuple

if __package__:
    from . import watch_metrics as metrics
else:  # The execution engine also runs this file by absolute path.
    import watch_metrics as metrics


PROC = Path("/proc")
MIB = 1024**2
TICKS = os.sysconf("SC_CLK_TCK")
PAGE_SIZE = os.sysconf("SC_PAGE_SIZE")
OWN_PID = os.getpid()
UNAVAILABLE = "--"
UID = re.compile(r"^Uid:\s+(\d+)", re.MULTILINE)
PSS = re.compile(r"^Pss:\s+(\d+)", re.MULTILINE)
TCP_FIELD = re.compile(r"\b(uid|ino|sk|bytes_received|bytes_acked):([0-9a-f]+)\b")
SOCKET_LINK = re.compile(r"^socket:\[(\d+)\]$")


def read(path):
    try:
        return path.read_text(errors="replace")
    except OSError:
        return ""


def command(argv, timeout=1):
    try:
        result = subprocess.run(
            argv, capture_output=True, text=True, errors="replace", timeout=timeout,
            env={**os.environ, "LC_ALL": "C"},
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout if result.returncode == 0 else None


class Task(NamedTuple):
    name: str
    parent: int
    state: str
    ticks: int
    started: int
    threads: int
    rss: int
    last_cpu: int
    minor_faults: int
    major_faults: int


class Process(NamedTuple):
    task: Task
    pss: int | None
    name: str


def task_stat(path):
    raw = read(path)
    start, end = raw.find("("), raw.rfind(")")
    fields = raw[end + 1:].split()
    if start < 0 or len(fields) < 37:
        return None
    return Task(
        raw[start + 1:end], int(fields[1]), fields[0], int(fields[11]) + int(fields[12]),
        int(fields[19]), int(fields[17]), max(0, int(fields[21])) * PAGE_SIZE, int(fields[36]),
        int(fields[7]), int(fields[9]),
    )


def paired(values, *keys):
    return tuple(values[key] for key in keys) if all(key in values for key in keys) else None


def counters(raw):
    values = {}
    for line in raw.splitlines():
        key, _, value = line.partition(":")
        if value.strip():
            values[key] = int(value.split()[0])
    return values


def process_name(entry, fallback):
    argv = read(entry / "cmdline").split("\0", 2)
    program = os.path.basename(argv[0])
    if not program or any(char.isspace() for char in program):
        return fallback
    if program.startswith("python") and len(argv) > 1 and argv[1].endswith(".py"):
        return f"{program} {os.path.basename(argv[1])}"
    return program


def owned_task(entry, uid):
    owner = UID.search(read(entry / "status"))
    if owner is None or int(owner[1]) != uid:
        return None
    task = task_stat(entry / "stat")
    return task if task and task.state != "Z" else None


def user_tasks(uid):
    tasks, io = {}, {}
    for entry in PROC.iterdir():
        if not entry.name.isdecimal() or int(entry.name) == OWN_PID:
            continue
        stat = owned_task(entry, uid)
        if stat is None or stat.parent == OWN_PID:
            continue
        pid = int(entry.name)
        tasks[pid] = stat
        io[pid, stat.started] = paired(counters(read(entry / "io")), "read_bytes", "write_bytes")
    return tasks, io


def link_target(path):
    try:
        return path.readlink()
    except OSError:
        return None


def project_entry(project, entry):
    cwd = link_target(entry / "cwd")
    exe = link_target(entry / "exe")
    if any(path and path.is_absolute() and path.is_relative_to(project) for path in (cwd, exe)):
        return True

    argv = read(entry / "cmdline").split("\0")
    # An interpreter can be launched from outside the project. Look at its
    # first file operand, without interpreting shell text or data options.
    operand = None
    for arg in argv[1:]:
        if arg in ("-c", "-e", "-m", "--eval"):
            break
        if arg and not arg.startswith("-"):
            operand = arg
            break
    for arg in (argv[0] if "/" in argv[0] else None, operand):
        if not arg:
            continue
        path = Path(arg)
        if not path.is_absolute():
            if cwd is None or not cwd.is_absolute():
                continue
            path = cwd / path
        try:
            if path.is_file() and path.resolve().is_relative_to(project):
                return True
        except (OSError, RuntimeError):
            continue
    return False


class ProjectScope:
    def __init__(self, directory, roots):
        self.directory = directory
        self.roots = roots
        self.tracked = set()

    def select(self, tasks):
        if self.directory is None and not self.roots:
            return tasks
        pinned = self.roots | self.tracked
        selected, children = {}, defaultdict(list)
        for pid, task in tasks.items():
            children[task.parent].append(pid)
            if (pid, task.started) in pinned or (
                self.directory is not None and project_entry(self.directory, PROC / str(pid))
            ):
                selected[pid] = task
        queue = deque(selected)
        while queue:
            parent = queue.popleft()
            for child in children[parent]:
                if child not in selected and tasks[child].started >= tasks[parent].started:
                    selected[child] = tasks[child]
                    queue.append(child)
        # Retain observed workers when they change directories or are reparented.
        self.tracked = {(pid, task.started) for pid, task in selected.items()}
        return selected


def process_details(tasks):
    processes, threads, thread_io = {}, {}, {}
    for pid, stat in tasks.items():
        entry = PROC / str(pid)
        rollup = PSS.search(read(entry / "smaps_rollup"))
        processes[pid] = Process(stat, int(rollup[1]) * 1024 if rollup else None, process_name(entry, stat.name))
        try:
            for thread in (entry / "task").iterdir():
                if thread.name.isdecimal() and (value := task_stat(thread / "stat")):
                    key = pid, stat.started, int(thread.name), value.started
                    threads[key] = value
                    # Thread counters do not include I/O inherited from reaped children.
                    io = counters(read(thread / "io"))
                    thread_io[key] = tuple(io.get(k) for k in
                                           ("read_bytes", "write_bytes", "rchar", "wchar", "syscr", "syscw")) + (
                        metrics.wait_ns(thread),)
        except OSError:
            continue
    return processes, threads, thread_io


def default_interface():
    routes = [row.split() for row in read(PROC / "net/route").splitlines()[1:]]
    defaults = [row for row in routes if row[1] == "00000000" and int(row[3], 16) & 1]
    return min(defaults, key=lambda row: int(row[6]))[0] if defaults else None


def host_counters(interface, disks):
    cpu = read(PROC / "stat").partition("\n")[0].split()[1:9]
    cpu = tuple(map(int, cpu)) if len(cpu) == 8 else None
    memory = counters(read(PROC / "meminfo"))
    disk = {}
    for line in read(PROC / "diskstats").splitlines():
        fields = line.split()
        if len(fields) >= 14 and fields[2] in disks:
            disk[fields[2]] = (int(fields[5]) * 512, int(fields[9]) * 512, int(fields[12]),
                               int(fields[3]) + int(fields[7]), int(fields[6]) + int(fields[10]), int(fields[13]))
    network = None
    for line in read(PROC / "net/dev").splitlines()[2:]:
        name, _, raw = line.partition(":")
        if name.strip() == interface:
            values = raw.split()
            network = (int(values[0]), int(values[8]))
            break
    return cpu, memory, disk, network


def tcp_counters(ss, uid):
    if not ss:
        return None
    output = command([ss, "-H", "-tin", "-e", "state", "established"])
    if output is None:
        return None
    sockets = {}
    seen = {}
    # ss prints the socket identity on one line and TCP_INFO on the next.
    for record in re.split(r"\n(?=\S)", output):
        fields = dict(TCP_FIELD.findall(record))
        inode = fields.get("ino")
        owner = fields.get("uid", "0")
        if inode and inode != "0" and owner.isdecimal() and int(owner) == uid:
            key = (inode, fields.get("sk"))
            # A missing TCP_INFO field cannot establish a zero byte count.
            rx, tx = fields.get("bytes_received", ""), fields.get("bytes_acked", "")
            # Multiple fd owners still describe one socket. Do not charge
            # either reading of an ambiguous repeated inode.
            if inode in seen:
                sockets[seen[inode]] = (None,) * 4
                continue
            seen[inode] = key
            cookie = key[1] and key[1].strip("0")
            sockets[key] = (int(rx) if cookie and rx.isdecimal() else None,
                            int(tx) if cookie and tx.isdecimal() else None,
                            *metrics.tcp_details(record))
    return sockets


def task_socket_inodes(processes):
    inodes, observed = set(), 0
    for pid in processes:
        try:
            links = list((PROC / str(pid) / "fd").iterdir())
        except OSError:
            continue
        complete = True
        for fd in links:
            target = link_target(fd)
            if target is None:
                complete = False
            elif match := SOCKET_LINK.fullmatch(str(target)):
                inodes.add(match[1])
        observed += complete
    return inodes, observed


def tcp_rates(current, previous, seconds):
    if current is None or previous is None or not seconds:
        return None, None
    if not current:
        return 0, 0
    flows = [rates(value[:2], previous[key][:2], seconds) for key, value in current.items() if key in previous]
    return tuple(observed_sum(flow[i] for flow in flows) for i in (0, 1))


def number(value, cast=float):
    try:
        result = cast(value.strip())
    except ValueError:
        return None
    return result if math.isfinite(result) else None


def gpu_counters(smi):
    if not smi:
        return None
    fmt = "--format=csv,noheader,nounits"
    devices = command([smi, "--query-gpu=index,uuid,name,utilization.gpu,utilization.memory,"
                          "memory.used,memory.total,power.draw", fmt])
    apps = command([smi, "--query-compute-apps=gpu_uuid,pid,used_gpu_memory", fmt])
    if devices is None or apps is None:
        return None
    cards = {}
    partial = False
    for row in csv.reader(devices.splitlines()):
        if (len(row) == 8 and row[1].strip() and row[1].strip() not in cards
                and (index := number(row[0], int)) is not None):
            cards[row[1].strip()] = {
                "index": index, "uuid": row[1].strip(), "name": row[2].strip(),
                "gpu_pct": number(row[3]), "memory_activity_pct": number(row[4]),
                "used_mib": number(row[5], int), "total_mib": number(row[6], int),
                "power_w": number(row[7]), "processes": [],
            }
        elif row:
            partial = True
    applications = {}
    for row in csv.reader(apps.splitlines()):
        if (len(row) == 3 and row[0].strip() in cards
                and (pid := number(row[1], int)) is not None and pid > 0):
            key = (row[0].strip(), pid)
            if key not in applications:
                vram = number(row[2], int)
                applications[key] = vram if vram is not None and vram >= 0 else None
                continue
            # Conflicting values for one context have no reliable ordering.
            applications[key] = None
        if row:
            partial = True
    if partial:
        for card in cards.values():
            card["query_partial"] = True
            card["conflict_excluded"] = True
    return cards, [(*key, value) for key, value in applications.items()]


def gpu_process_counters(smi, identities):
    usage = {}
    indices = sorted({index for index, pid in identities})
    # Some driver versions accept at most four devices per pmon invocation.
    for offset in range(0, len(indices), 4):
        selector = ",".join(map(str, indices[offset:offset + 4]))
        output = command([smi, "pmon", "-i", selector, "-s", "u", "-c", "1"], timeout=2.5)
        for line in (output or "").splitlines():
            fields = line.split()
            if len(fields) >= 5 and fields[0].isdigit() and fields[1].isdigit():
                key = int(fields[0]), int(fields[1])
                if key in identities:
                    usage[(*key, identities[key])] = number(fields[3]), number(fields[4])
    return time.monotonic(), usage


def delta(current, previous, seconds):
    if current is None or previous is None or not seconds or current < previous:
        return None
    return (current - previous) / seconds


def rates(current, previous, seconds, width=2):
    current = current if current is not None else (None,) * width
    previous = previous if previous is not None else (None,) * width
    return tuple(delta(value, old, seconds) for value, old in zip(current, previous))


def observed_sum(values):
    known = [value for value in values if value is not None]
    return sum(known) if known else None


# Per sampler, per counter family. Never evict identities and accidentally
# count a rebound as fresh work. Only currently observed rows are visited.
WATERMARK_LIMIT = 16384


def byte_delta(current, previous, high):
    """Accumulate exact known bytes. Do not charge a reset followed by a rebound twice."""
    total, known, ambiguous = 0, False, False
    for key, row in (current or {}).items():
        if key not in high and len(high) >= WATERMARK_LIMIT:
            ambiguous = True
            continue
        old = (previous or {}).get(key, (None, None))
        top = high.get(key, (0, 0))
        high[key] = tuple(max(top[i], row[i] or 0) for i in range(2))
        for i in range(2):
            a, b = old[i], row[i]
            if a is None or b is None or b < a:
                continue
            inc = max(0, b - max(a, top[i]))
            ambiguous |= inc != b - a
            total += inc
            known = True
    return (total if known else None), ambiguous


class Monitor:
    def __init__(self, args, uid, pool, selector):
        self.args, self.uid, self.pool = args, uid, pool
        self.selector = selector
        self.scope = {
            "type": "project" if selector.directory is not None or selector.roots else "user",
            "directory": str(selector.directory) if selector.directory is not None else None,
            "root_pids": sorted(pid for pid, _ in selector.roots),
        }
        self.project_mode = self.scope["type"] == "project"
        self.interface = args.interface or default_interface()
        speed = number(read(Path("/sys/class/net") / self.interface / "speed")) if self.interface else None
        self.link_mbps = speed if speed is not None and speed > 0 else None
        self.disks = {entry.name for entry in Path("/sys/block").iterdir()
                      if "/virtual/" not in str(entry.resolve())}
        self.smi, self.ss = shutil.which("nvidia-smi"), shutil.which("ss")
        skip_pid = os.environ.get("_BIOOPT_WATCH_SKIP_GPU_PID")
        self.cpu_only = bool(skip_pid and [skip_pid] == [str(pid) for pid in self.scope["root_pids"]]
                             and self.scope["directory"] is None and args.until_exit)
        self.host = socket.gethostname()
        self.logical_cpus = os.cpu_count()
        self.previous = None
        self.pss_peak = None
        self.pmon_future = None
        self.pmon_sample = None
        self.pmon_started = 0.0
        self.nfs_previous = None

    def gpu_rows(self, raw, processes, now):
        if self.pmon_future and self.pmon_future.done():
            self.pmon_sample = self.pmon_future.result()
            self.pmon_future = None
        if raw is None:
            return None
        cards, apps = raw
        stamp, usage = self.pmon_sample or (None, {})
        age = max(0., now - stamp) if stamp is not None else None
        if age is not None and age > 3:
            usage, age = {}, None
        identities = {}
        other = defaultdict(set)
        for uuid, pid, vram in apps:
            if uuid not in cards:
                continue
            if pid not in processes:
                other[uuid].add(pid)
                continue
            card = cards[uuid]
            proc = processes[pid]
            key = card["index"], pid
            identities[key] = proc.task.started
            sm, mem = usage.get((*key, proc.task.started), (None, None))
            card["processes"].append({
                "pid": pid, "name": proc.name, "vram_mib": vram,
                "sm_pct": sm, "memory_activity_pct": mem,
            })
        selected = sorted((card for card in cards.values() if card["processes"]), key=lambda card: card["index"])
        if selected and self.pmon_future is None and now - self.pmon_started >= 1:
            self.pmon_started = now
            self.pmon_future = self.pool.submit(gpu_process_counters, self.smi, identities)
        for card in selected:
            card["tracked_vram_mib"] = observed_sum(row["vram_mib"] for row in card["processes"])
            if self.scope["type"] == "user":
                card["user_vram_mib"] = card["tracked_vram_mib"]
            card["process_sample_age_seconds"] = age
            card["other_compute_processes"] = len(other[card["uuid"]])
            card["process_sample_monotonic"] = stamp if age is not None else None
        return selected

    def sample(self):
        now = time.monotonic()
        timestamp = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
        gpu_future = None if self.cpu_only else self.pool.submit(gpu_counters, self.smi)
        tcp_future = self.pool.submit(tcp_counters, self.ss, self.uid)
        tasks, user_io = user_tasks(self.uid)
        processes, threads, thread_io = process_details(self.selector.select(tasks))
        cpu, mem, disk, net = host_counters(self.interface, self.disks)
        inodes, fd_observed = task_socket_inodes(processes) if self.project_mode else (set(), 0)
        tcp = tcp_future.result()
        tracked_tcp = None
        if tcp is not None and self.project_mode and (fd_observed or inodes or not processes):
            tracked_tcp = {key: value for key, value in tcp.items() if key[0] in inodes}
        (old_time, old_processes, old_threads, old_thread_io, old_cpu, old_disk, old_net,
         old_tcp, old_user_io, old_tracked_tcp) = self.previous or (now, {}, {}, {}, None, {}, None, None, {}, None)
        elapsed = now - old_time
        self.previous = now, processes, threads, thread_io, cpu, disk, net, tcp, user_io, tracked_tcp
        user_io_rates = {key: rates(values, old_user_io.get(key), elapsed) for key, values in user_io.items()}

        faults = [rates((p.task.minor_faults, p.task.major_faults),
                        (old.task.minor_faults, old.task.major_faults), elapsed)
                  for pid, p in processes.items() if (old := old_processes.get(pid))
                  and old.task.started == p.task.started]
        nfs = metrics.nfs_counters(PROC)
        rpc, rpc_retx = rates(nfs, self.nfs_previous, elapsed)
        self.nfs_previous = nfs
        thread_rows = []
        tracked_io_rates = defaultdict(list)
        for key, task in threads.items():
            pid, _, tid, _ = key
            old = old_threads.get(key)
            load = delta(task.ticks, old.ticks if old else None, elapsed)
            if load:
                thread_rows.append({"pid": pid, "tid": tid, "name": task.name,
                                    "last_cpu": task.last_cpu, "cpu_pct": load * 100 / TICKS})
            tracked_io_rates[pid].append(rates(thread_io[key], old_thread_io.get(key), elapsed, width=7))
        thread_rows.sort(key=lambda row: (-row["cpu_pct"], row["pid"], row["tid"]))

        process_rows = []
        cpu_ticks = []
        # Retain the watermark across gaps. Recycled PIDs have a new start time.
        self._cpu_high = getattr(self, "_cpu_high", {})
        cpu_rebound = False
        for pid, (task, pss, name) in processes.items():
            old_task = old_processes[pid].task if pid in old_processes else None
            same_process = old_task is not None and task.started == old_task.started
            identity = pid, task.started
            high = self._cpu_high.get(identity, 0)
            tracked = identity in self._cpu_high or len(self._cpu_high) < WATERMARK_LIMIT
            if tracked:
                self._cpu_high[identity] = max(high, task.ticks)
            if tracked and same_process and elapsed > 0 and task.ticks >= old_task.ticks:
                cpu_rebound |= old_task.ticks < high
                cpu_ticks.append(max(0, task.ticks - max(old_task.ticks, high)))
            load = delta(task.ticks, old_task.ticks if same_process else None, elapsed)
            read_bps = observed_sum(row[0] for row in tracked_io_rates[pid])
            write_bps = observed_sum(row[1] for row in tracked_io_rates[pid])
            process_rows.append({
                "pid": pid, "ppid": task.parent, "start_ticks": task.started, "name": name, "state": task.state,
                "cpu_pct": load * 100 / TICKS if load is not None else None,
                "thread_count": task.threads, "rss_bytes": task.rss, "pss_bytes": pss,
                "read_Bps": read_bps, "write_Bps": write_bps,
            })
        process_rows.sort(key=lambda row: (-(row["cpu_pct"] or 0), -row["rss_bytes"], row["pid"]))

        pss = observed_sum(row["pss_bytes"] for row in process_rows) if process_rows else 0
        if pss is not None:
            self.pss_peak = max(self.pss_peak or 0, pss)
        total = mem.get("MemTotal", 0) * 1024
        available = mem.get("MemAvailable")
        host_busy = host_wait = None
        if cpu is not None and old_cpu is not None and (ticks := sum(cpu) - sum(old_cpu)) > 0:
            host_wait = 100 * max(0, cpu[4] - old_cpu[4]) / ticks
            host_busy = 100 * (1 - (cpu[3] - old_cpu[3]) / ticks) - host_wait

        disk_rows = []
        for name, values in sorted(disk.items()):
            rd, wr, busy, *_ = rates(values, old_disk.get(name), elapsed, width=6)
            disk_rows.append({**metrics.disk_extra(values, old_disk.get(name), elapsed), "name": name, "read_Bps": rd, "write_Bps": wr,
                              "busy_pct": min(100., busy / 10) if busy is not None else None})
        host_rx, host_tx = rates(net, old_net, elapsed)
        tcp_rx, tcp_tx = tcp_rates(tcp, old_tcp, elapsed)
        tracked_rx, tracked_tx = tcp_rates(tracked_tcp, old_tracked_tcp, elapsed)
        # Time coverage alone cannot detect missing contributors within a sample.
        # Validate both endpoints. Keep the known subset in the observed rates.
        io_visible = all(len(tracked_io_rates[pid]) == p.task.threads for pid, p in processes.items())
        fd_visible = fd_observed == len(processes)
        old_io_visible, old_fd_visible = getattr(self, "_visible", (False, False))
        self._visible = io_visible, fd_visible
        io_complete = (io_visible and old_io_visible and threads.keys() == old_threads.keys()
                       and all(r is not None and w is not None
                               for rows in tracked_io_rates.values() for r, w, *_ in rows))
        same_pids = (processes.keys() == old_processes.keys() and
                     all(p.task.started == old_processes[pid].task.started for pid, p in processes.items()))
        tcp_complete = (same_pids and fd_visible and old_fd_visible and tracked_tcp is not None
                        and old_tracked_tcp is not None and tracked_tcp.keys() == old_tracked_tcp.keys()
                        and all(k[1] and all(v is not None for v in
                                           rates(values[:2], old_tracked_tcp[k][:2], elapsed))
                                for k, values in tracked_tcp.items()))
        self._io_high = getattr(self, "_io_high", {})
        self._tcp_high = getattr(self, "_tcp_high", {})
        io_bytes, io_rebound = byte_delta(thread_io, old_thread_io, self._io_high)
        tcp_bytes, tcp_rebound = byte_delta(tracked_tcp, old_tracked_tcp, self._tcp_high)
        if not tracked_tcp:
            tracked_rx = tracked_tx = None
        if not tcp:
            tcp_rx = tcp_tx = None
        task_reads = observed_sum(row["read_Bps"] for row in process_rows)
        task_writes = observed_sum(row["write_Bps"] for row in process_rows)
        task_io_processes = sum(row["read_Bps"] is not None or row["write_Bps"] is not None
                                for row in process_rows)
        user_reads, user_writes, user_io_processes = task_reads, task_writes, task_io_processes
        if self.project_mode:
            user_reads = observed_sum(rd for rd, _ in user_io_rates.values())
            user_writes = observed_sum(wr for _, wr in user_io_rates.values())
            user_io_processes = sum(rd is not None or wr is not None for rd, wr in user_io_rates.values())

        cpu_pct = observed_sum(row["cpu_pct"] for row in process_rows) if process_rows else 0
        def thread_total(index):
            return observed_sum(row[index] for rows in tracked_io_rates.values() for row in rows)

        wait = thread_total(6)
        tcp_rows = tracked_tcp or {}
        rtt = [v[2] for v in tcp_rows.values() if v[2] is not None]
        retrans = observed_sum(delta(v[3], old_tracked_tcp[k][3], elapsed)
                               for k, v in tcp_rows.items() if old_tracked_tcp and k in old_tracked_tcp)
        bounds = {}
        for pid, started in self.selector.roots:
            if pid in processes and processes[pid].task.started == started:
                bounds[str(pid)] = metrics.limits(pid)
        cpu_metrics = {"tracked_cpu_complete": bool(processes) and same_pids and not cpu_rebound
                                               and len(cpu_ticks) == len(processes),
                       "tracked_cpu_delta_ticks": sum(cpu_ticks) if cpu_ticks else None,
                       "clock_ticks_per_second": TICKS,
                       "runnable_wait_s_per_s": wait / 1e9 if wait is not None else None,
                       "blocked_threads": sum(t.state == "D" for t in threads.values()),
                       "runnable_threads": sum(t.state == "R" for t in threads.values()),
                       "tracked_core_equivalents": cpu_pct / 100 if cpu_pct is not None else None,
                       "host_logical_cpus": self.logical_cpus, "host_busy_pct": host_busy, "host_iowait_pct": host_wait}
        memory_metrics = {"minor_faults_per_s": observed_sum(x[0] for x in faults),
                          "major_faults_per_s": observed_sum(x[1] for x in faults),
                          "tracked_observed_pss_bytes": pss, "peak_observed_pss_bytes": self.pss_peak,
                          "pss_processes": sum(row["pss_bytes"] is not None for row in process_rows),
                          "host_available_bytes": available * 1024 if available is not None else None,
                          "host_total_bytes": total or None}
        if self.scope["type"] == "user":
            cpu_metrics["user_core_equivalents"] = cpu_metrics["tracked_core_equivalents"]
            memory_metrics["user_observed_pss_bytes"] = pss
        raw_gpu = None if gpu_future is None else gpu_future.result()
        gpu_rows = self.gpu_rows(raw_gpu, processes, time.monotonic())
        if self.cpu_only:
            gpu_state = "skipped_cpu"
        elif not self.smi:
            gpu_state = "tool_unavailable"
        elif raw_gpu is None:
            gpu_state = "query_failed"
        elif not raw_gpu[0]:
            gpu_state = "no_visible_boards"
        else:
            gpu_state = "queried" if gpu_rows else "no_tracked_devices"
        return {
            # Evidence identifies the collector contract. It never certifies a sample by itself.
            "counter_evidence": dict.fromkeys(("cpu", "cpu_high_water", "byte_high_water", "memory", "io", "network", "gpu", "vram"), 1),
            "gpu_query": gpu_state,
            "watch_schema": 2, "root_limits": bounds,
            "time_utc": timestamp, "host": self.host, "user": self.args.user, "uid": self.uid,
            "interval_seconds": elapsed or None, "target_interval_seconds": self.args.interval,
            "scope": self.scope, "cpu": cpu_metrics, "memory": memory_metrics,
            "io": {"tracked_io_complete": io_complete and not io_rebound,
                   "tracked_io_delta_bytes": io_bytes,
                   "tracked_logical_read_Bps": thread_total(2), "tracked_logical_write_Bps": thread_total(3),
                   "tracked_read_calls_per_s": thread_total(4), "tracked_write_calls_per_s": thread_total(5),
                   "tracked_observed_read_Bps": task_reads,
                   "tracked_observed_write_Bps": task_writes,
                   "tracked_io_processes": task_io_processes,
                   "user_observed_read_Bps": user_reads,
                   "user_observed_write_Bps": user_writes,
                   "observed_processes": user_io_processes,
                   "user_processes": len(tasks),
                   "disks": disk_rows},
            "network": {"tracked_tcp_complete": tcp_complete and not tcp_rebound,
                        "tracked_tcp_delta_bytes": tcp_bytes,
                        "tracked_tcp_max_rtt_ms": max(rtt, default=None),
                        "tracked_tcp_retrans_per_s": retrans, "host_nfs_rpc_per_s": rpc,
                        "host_nfs_retrans_per_s": rpc_retx,
                        "interface": self.interface, "link_Mbps": self.link_mbps,
                        "host_rx_Bps": host_rx, "host_tx_Bps": host_tx,
                        "user_tcp_rx_Bps_estimate": tcp_rx, "user_tcp_tx_Bps_estimate": tcp_tx,
                        "tracked_tcp_rx_Bps_estimate": tracked_rx, "tracked_tcp_tx_Bps_estimate": tracked_tx,
                        "tracked_tcp_fd_observed_processes": fd_observed,
                        "tracked_tcp_connections": len(tracked_tcp) if tracked_tcp is not None else None},
            "gpus": gpu_rows,
            "processes": process_rows, "active_threads": thread_rows,
            "threads_seen": len(threads),
        }


def fmt(value, spec=".1f", unit="", scale=1):
    return UNAVAILABLE if value is None else f"{value / scale:{spec}}{unit}"


def mib(value):
    return fmt(value, ".0f", scale=MIB)


def gib(value):
    return fmt(value, unit=" GiB", scale=1024 * MIB)


def throughput(value):
    return fmt(value, ".2f", " MiB/s", MIB)


def net_rate(value, capacity=None):
    rate = value * 8 / 1e6 if value is not None else None
    percent = f" ({rate / capacity:.1%})" if rate is not None and capacity else ""
    return fmt(rate, ".2f", " Mb/s") + percent


def display_name(name):
    return "".join(char if char.isprintable() else "?" for char in name)


def render(frame, top, top_threads):
    cpu, ram, io, net = (frame[key] for key in ("cpu", "memory", "io", "network"))
    processes, threads, gpus = (frame[key] for key in ("processes", "active_threads", "gpus"))
    title = f"BioOpt Monitor  {frame['host']}  |  {frame['user']} (UID {frame['uid']})  |  {frame['time_utc']}"
    lines = [title, "=" * len(title)]
    scope = frame["scope"]
    project_mode = scope["type"] == "project"
    label = "Project" if project_mode else "User"
    if project_mode:
        selection = [display_name(scope["directory"])] if scope["directory"] else []
        if scope["root_pids"]:
            selection.append("Root PIDs " + ", ".join(map(str, scope["root_pids"])))
        lines.append("Project  " + "  |  ".join(selection))
    cpu_line = f"CPU  {label} {fmt(cpu['tracked_core_equivalents'], '.2f')} logical cores"
    ram_line = (f"RAM  {label} PSS {gib(ram['tracked_observed_pss_bytes'])}  "
                f"peak {gib(ram['peak_observed_pss_bytes'])}  ({ram['pss_processes']}/{len(processes)} PIDs)")
    if not project_mode:
        cpu_line += (f"  |  Host {fmt(cpu['host_busy_pct'], unit='%')} busy / {cpu['host_logical_cpus']} threads"
                     f"  |  I/O wait {fmt(cpu['host_iowait_pct'], unit='%')}")
        ram_line += f"  |  Host available {gib(ram['host_available_bytes'])} / {gib(ram['host_total_bytes'])}"
    lines.extend((cpu_line, ram_line))
    lines.append(f"Run queue wait {fmt(cpu.get('runnable_wait_s_per_s'), '.2f')} thread-s/s  "
                 f"D-state {cpu.get('blocked_threads', '--')}  major faults/s {fmt(ram.get('major_faults_per_s'))}")
    if project_mode:
        lines.append(f"I/O  Project est.  R {throughput(io['tracked_observed_read_Bps'])}  "
                     f"W {throughput(io['tracked_observed_write_Bps'])}  "
                     f"({io['tracked_io_processes']}/{len(processes)} PIDs)")
        lines.append(f"     Logical R {throughput(io.get('tracked_logical_read_Bps'))}  "
                     f"W {throughput(io.get('tracked_logical_write_Bps'))}  "
                     f"TCP max RTT {fmt(net.get('tracked_tcp_max_rtt_ms'))} ms")
    user_io_label = "User raw est." if project_mode else "User total est."
    lines.append(f"I/O  {user_io_label}  R {throughput(io['user_observed_read_Bps'])}  "
                 f"W {throughput(io['user_observed_write_Bps'])}  ({io['observed_processes']}/{io['user_processes']} PIDs)")
    for disk in io["disks"]:
        lines.append(f"     Host {disk['name']:<9} busy {fmt(disk['busy_pct'], unit='%'):>6}  "
                     f"R {throughput(disk['read_Bps'])}  W {throughput(disk['write_Bps'])}")
    lines.append(f"NET  {net['interface'] or UNAVAILABLE}  RX {net_rate(net['host_rx_Bps'], net['link_Mbps'])}  "
                 f"TX {net_rate(net['host_tx_Bps'], net['link_Mbps'])}")
    lines.append(f"     User TCP total est.  RX {net_rate(net['user_tcp_rx_Bps_estimate'])}  "
                 f"TX {net_rate(net['user_tcp_tx_Bps_estimate'])}")
    if project_mode:
        lines.append(f"     Project TCP est.  RX {net_rate(net['tracked_tcp_rx_Bps_estimate'])}  "
                     f"TX {net_rate(net['tracked_tcp_tx_Bps_estimate'])}  "
                     f"({net['tracked_tcp_fd_observed_processes']}/{len(processes)} PIDs)")

    lines.append(f"\n-- GPUs with {label.lower()} compute contexts  |  Process SM sampled about once per second --------------")
    if gpus is None:
        lines.append("NVIDIA GPU data unavailable")
    elif not gpus:
        lines.append(f"No NVIDIA compute context for this {label.lower()}")
    else:
        columns = f"{'Project VRAM / capacity (MiB)':>30}" if project_mode else (
            f"{'Card GPU':>8} {'Mem busy':>8}  {'User / card / total VRAM (MiB)':>32}  {'Power':>7}"
        )
        lines.append(f"{'GPU':>3}  {'Model':<24} {columns}")
        for card in gpus:
            keys = ("tracked_vram_mib", "total_mib") if project_mode else ("tracked_vram_mib", "used_mib", "total_mib")
            vram = " / ".join(fmt(card[key], ".0f") for key in keys)
            values = f"{vram:>30}" if project_mode else (
                f"{fmt(card['gpu_pct'], '.0f', '%'):>8} {fmt(card['memory_activity_pct'], '.0f', '%'):>8}  "
                f"{vram:>32}  {fmt(card['power_w'], '.0f', ' W'):>7}"
            )
            lines.append(f"{card['index']:>3}  {card['name']:<24.24} {values}")
            if card.get("other_compute_processes"):
                lines.append(f"     Other compute contexts on device: {card['other_compute_processes']} PIDs")
            for row in card["processes"]:
                lines.append(f"     PID {row['pid']:<8} {display_name(row['name']):<17.17} "
                             f"SM {fmt(row['sm_pct'], '.0f', '%'):>4}  "
                             f"mem busy {fmt(row['memory_activity_pct'], '.0f', '%'):>4}  "
                             f"VRAM {fmt(row['vram_mib'], '.0f', ' MiB')}")

    lines.append(f"\n-- CPU processes ({len(processes)})  |  CPU% uses 100% per logical core --------------------------")
    if project_mode and not processes:
        lines.append("Waiting for project processes")
    io_columns = f" {'R MiB/s':>8} {'W MiB/s':>8}"
    lines.append(f"{'PID':>8} {'S':>2} {'THR':>5} {'CPU%':>7} {'PSS MiB':>9} {'RSS MiB':>9}{io_columns}  COMMAND")
    for row in processes[:top]:
        io_values = (
            f" {fmt(row['read_Bps'], '.2f', scale=MIB):>8} {fmt(row['write_Bps'], '.2f', scale=MIB):>8}"
        )
        lines.append(f"{row['pid']:>8} {row['state']:>2} {row['thread_count']:>5} {fmt(row['cpu_pct']):>7} "
                     f"{mib(row['pss_bytes']):>9} {mib(row['rss_bytes']):>9}{io_values}  {display_name(row['name'])}")
    if top_threads:
        lines.append(f"\n-- Active CPU threads ({len(threads)} active / {frame['threads_seen']} sampled) -------------------------------")
        lines.append(f"{'PID':>8} {'TID':>8} {'LAST CPU':>8} {'CPU%':>7}  THREAD")
        for row in threads[:top_threads]:
            lines.append(f"{row['pid']:>8} {row['tid']:>8} {row['last_cpu']:>8} {fmt(row['cpu_pct']):>7}  "
                         f"{display_name(row['name'])}")
        if not threads:
            lines.append("Waiting for CPU deltas" if frame["interval_seconds"] is None else "No active threads sampled")
    return "\n".join(lines).splitlines()


def positive(value):
    parsed = float(value)
    if not math.isfinite(parsed) or parsed <= 0:
        raise argparse.ArgumentTypeError("must be a positive finite number")
    return parsed


def count_arg(value):
    parsed = int(value)
    if parsed < 0:
        raise argparse.ArgumentTypeError("must be nonnegative")
    return parsed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-u", "--user", help="Linux account to monitor (default: current account)")
    parser.add_argument("--project", type=Path, metavar="DIR",
                        help="select processes by project directory, executable or first file argument, and their descendants")
    parser.add_argument("--pid", type=int, action="append", default=[], metavar="PID",
                        help="pin an existing root process and its descendants (repeatable)")
    parser.add_argument("--until-exit", action="store_true",
                        help="write the final frame and exit after the pinned tasks and observed descendants exit")
    parser.add_argument("-i", "--interval", type=positive, default=0.5, metavar="SECONDS",
                        help="target sampling period (default: 0.5)")
    parser.add_argument("--interface", help="host network interface (default: primary route)")
    parser.add_argument("--top", type=count_arg, default=12, metavar="N", help="process rows shown (default: 12)")
    parser.add_argument("--threads", type=count_arg, default=8, metavar="N", help="active thread rows shown (default: 8)")
    limit = parser.add_mutually_exclusive_group()
    limit.add_argument("--count", type=count_arg, default=0, metavar="N", help="stop after N frames (0: continuous)")
    limit.add_argument("--once", action="store_true", help="print one frame after a warm-up sample")
    parser.add_argument("--log", type=Path, metavar="FILE", help="append every displayed sample to JSONL")
    args = parser.parse_args()
    if args.until_exit and (not args.pid or args.project is not None):
        parser.error("--until-exit requires --pid without --project")
    if args.user is None:
        uid = os.getuid()
        try:
            args.user = pwd.getpwuid(uid).pw_name
        except KeyError:
            parser.error(f"no Linux account for current UID {uid}")
    else:
        try:
            uid = pwd.getpwnam(args.user).pw_uid
        except KeyError:
            parser.error(f"unknown Linux user: {args.user}")
    project = None
    if args.project is not None:
        try:
            project = args.project.expanduser().resolve(strict=True)
        except (OSError, RuntimeError):
            parser.error(f"project directory not found: {args.project}")
        if not project.is_dir():
            parser.error(f"not a project directory: {project}")
    roots = set()
    for pid in args.pid:
        root = owned_task(PROC / str(pid), uid) if pid > 0 and pid != OWN_PID else None
        if root is None:
            parser.error(f"PID {pid} is not a live, visible process owned by {args.user}")
        roots.add((pid, root.started))
    selector = ProjectScope(project, roots)
    if args.interface and args.interface not in os.listdir("/sys/class/net"):
        parser.error(f"unknown interface: {args.interface}")
    try:
        log = args.log.open("a", encoding="utf8", buffering=1) if args.log else None
    except OSError as exc:
        parser.error(str(exc))

    def watch(monitor, screen=None):
        offset, horizontal, thread_limit = 0, 0, args.threads
        if screen is not None:
            try:
                curses.curs_set(0)
            except curses.error:
                pass
        deadline = time.monotonic()
        if args.once:
            monitor.sample()
            deadline += args.interval
            time.sleep(max(0, deadline - time.monotonic()))

        frames = 0
        while True:
            frame = monitor.sample()
            if log is not None:
                log.write(json.dumps(frame, ensure_ascii=True, separators=(",", ":")) + "\n")
            frames += 1
            deadline += args.interval
            # If a sample overruns, skip missed ticks instead of emitting catch-up frames.
            now = time.monotonic()
            if deadline < now:
                deadline += (math.floor((now - deadline) / args.interval) + 1) * args.interval
            lines = render(frame, args.top, thread_limit)
            finished = args.once or frames == args.count or (args.until_exit and not frame["processes"])
            if screen is None:
                print("\n".join(lines), end="\n" if finished else "\n\n", flush=True)
                if finished:
                    return
                time.sleep(max(0, deadline - time.monotonic()))
                continue
            while True:
                height, width = screen.getmaxyx()
                visible = max(1, height - 2)
                offset = min(max(0, offset), max(0, len(lines) - 1 - visible))
                horizontal = min(max(0, horizontal), max(0, max(map(len, lines)) - width + 1))
                screen.erase()
                if width > 1 and height > 2:
                    screen.addnstr(0, 0, lines[0][horizontal:], width - 1, curses.A_BOLD)
                    for row, line in enumerate(lines[1 + offset:1 + offset + visible], start=1):
                        screen.addnstr(row, 0, line[horizontal:], width - 1)
                    dt = fmt(frame["interval_seconds"], ".2f", "s")
                    footer = f"q Quit  |  Arrows/PgUp/PgDn Scroll  |  t Threads  |  Sample {dt}  |  -- Unavailable"
                    screen.addnstr(height - 1, 0, footer, width - 1, curses.A_REVERSE)
                screen.refresh()
                remaining = deadline - time.monotonic()
                if finished or remaining <= 0:
                    break
                screen.timeout(max(1, math.ceil(1000 * remaining)))
                key = screen.getch()
                if key in (ord("q"), ord("Q"), 27):
                    return
                if key in (curses.KEY_DOWN, curses.KEY_UP, curses.KEY_NPAGE, curses.KEY_PPAGE):
                    offset += {curses.KEY_DOWN: 1, curses.KEY_UP: -1,
                               curses.KEY_NPAGE: visible, curses.KEY_PPAGE: -visible}[key]
                elif key in (curses.KEY_LEFT, curses.KEY_RIGHT):
                    horizontal += 8 if key == curses.KEY_RIGHT else -8
                elif key == ord("t"):
                    thread_limit = 0 if thread_limit else args.threads
                    lines = render(frame, args.top, thread_limit)
            if finished:
                return

    try:
        with ThreadPoolExecutor(max_workers=3) as pool:
            monitor = Monitor(args, uid, pool, selector)
            if not args.once and not args.count and sys.stdout.isatty() and sys.stdin.isatty() and os.environ.get("TERM", "dumb") != "dumb":
                curses.wrapper(lambda screen: watch(monitor, screen))
            else:
                watch(monitor)
    except (KeyboardInterrupt, BrokenPipeError):
        return
    finally:
        if log is not None:
            log.close()


if __name__ == "__main__":
    main()

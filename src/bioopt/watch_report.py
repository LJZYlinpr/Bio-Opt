"""Bounded-memory reduction of Linux Watch JSONL, including legacy samples."""
from collections import defaultdict
from datetime import datetime
import json
import math
from pathlib import Path

# Field, rate or gauge. Integrals are meaningful only over covered seconds.
FIELDS = {
    "cpu": ("tracked_core_equivalents", "runnable_wait_s_per_s", "blocked_threads", "runnable_threads"),
    "memory": ("tracked_observed_pss_bytes", "minor_faults_per_s", "major_faults_per_s"),
    "io": ("tracked_logical_read_Bps", "tracked_logical_write_Bps", "tracked_observed_read_Bps",
           "tracked_observed_write_Bps", "tracked_read_calls_per_s", "tracked_write_calls_per_s"),
    "network": ("tracked_tcp_connections", "tracked_tcp_rx_Bps_estimate", "tracked_tcp_tx_Bps_estimate",
                "tracked_tcp_max_rtt_ms", "tracked_tcp_retrans_per_s"),
}


class Metric:
    def __init__(self):
        self.seconds = self.total = 0.
        self.high = None
        self.samples = 0

    def add(self, value, dt):
        if isinstance(value, (float, int)) and math.isfinite(value):
            self.seconds += dt
            self.total += value * dt
            self.high = value if self.high is None else max(value, self.high)
            self.samples += 1

    def result(self):
        return dict(samples=self.samples, covered_s=self.seconds, peak=self.high,
                    mean=self.total / self.seconds if self.seconds else None,
                    integral=self.total if self.seconds else None)


class Window:
    def __init__(self, name="total", start=None, end=None):
        if start is not None and not (math.isfinite(start) and math.isfinite(end) and start < end):
            raise ValueError("Invalid watch interval")
        self.name, self.start, self.end = name, start, end
        self.count = self.gaps = self.boundaries = self.points = 0
        self.covered = 0.
        self.metrics = {k: {f: Metric() for f in fields} for k, fields in FIELDS.items()}
        self.devices = defaultdict(lambda: defaultdict(Metric))
        self.host_disks = defaultdict(lambda: defaultdict(Metric))
        self.host_nfs = defaultdict(Metric)
        self.last_gpu = {}
        self.pmon = defaultdict(int)
        self.limits = {}
        self.interval = 0.
        self.partial = defaultdict(int)
        self.device_missing = 0
        self.board_ids = None
        self.vram_conflict_excluded = True
        self.evidence = None
        self.elapsed = 0.
        self.observed = {}

    def record(self, key, amount, dt, method, divisor, unit):
        if type(amount) not in (int, float) or not math.isfinite(amount) or amount < 0:
            return
        row = self.observed.setdefault(key, dict(value=0, covered_s=0., method=method,
                                                 divisor=divisor, unit=unit))
        if row["method"] != method or row["divisor"] != divisor:
            row["method"] = "mixed"
            return
        row["value"] += amount
        row["covered_s"] += dt

    def collect_deltas(self, frame, dt):
        cpu = frame.get("cpu", {})
        ticks, hz = cpu.get("tracked_cpu_delta_ticks"), cpu.get("clock_ticks_per_second")
        if type(ticks) is int and type(hz) is int and hz > 0:
            self.record("cpu_core_s", ticks, dt, "ticks", hz, "core_s")
        elif "tracked_cpu_delta_ticks" not in cpu:
            rate = cpu.get("tracked_core_equivalents")
            if type(rate) in (int, float):
                self.record("cpu_core_s", rate * dt, dt, "rate_interval", 1, "core_s")
        for axis, key, raw, directions in (
            ("io", "io_mib", "tracked_io_delta_bytes", ("tracked_observed_read_Bps", "tracked_observed_write_Bps")),
            ("network", "tcp_mib", "tracked_tcp_delta_bytes", ("tracked_tcp_rx_Bps_estimate", "tracked_tcp_tx_Bps_estimate")),
        ):
            src = frame.get(axis, {})
            if raw in src:
                if type(src[raw]) is int:
                    self.record(key, src[raw], dt, "bytes", 2**20, "MiB")
            else:
                rates = [src.get(k) for k in directions]
                known = [v for v in rates if type(v) in (int, float) and math.isfinite(v) and v >= 0]
                if known:
                    self.record(key, sum(known)*dt, dt, "rate_interval", 2**20, "MiB")
        busy = [g.get("gpu_pct") for g in frame.get("gpus") or []]
        known = [v for v in busy if type(v) in (int, float) and 0 <= v <= 100]
        if known:
            self.record("gpu_board_busy_s", sum(known)*dt, dt, "board_pct_interval", 100, "board_s")

    def add(self, t0, t1, frame):
        lo = max(self.start, t0) if self.start is not None else t0
        hi = min(self.end, t1) if self.end is not None else t1
        if hi <= lo:
            return
        evidence = frame.get("counter_evidence")
        present = {k for k, v in evidence.items() if type(v) is int and v == 1} if isinstance(evidence, dict) else set()
        # A version number cannot substitute for absent or malformed fields.
        for axis, check, raw in (
            ("cpu", "tracked_cpu_complete", "tracked_cpu_delta_ticks"),
            ("io", "tracked_io_complete", "tracked_io_delta_bytes"),
            ("network", "tracked_tcp_complete", "tracked_tcp_delta_bytes"),
        ):
            group = frame.get(axis, {})
            value = group.get(raw)
            if (type(group.get(check)) is not bool or
                    (group.get(check) is True and raw in group and value is None) or
                    (value is not None and (type(value) is not int or value < 0)) or
                    (axis == "cpu" and value is not None and
                     (type(group.get("clock_ticks_per_second")) is not int or group["clock_ticks_per_second"] <= 0))):
                present.discard(axis)
        if any(not g.get("processes") for g in frame.get("gpus") or []):
            present.difference_update(("gpu", "vram"))
        self.evidence = present if self.evidence is None else self.evidence & present
        dt = hi - lo
        target = frame.get("target_interval_seconds") or .5
        self.interval = max(self.interval, target)
        if t1 - t0 > 2.5 * target:
            self.gaps += 1
            return
        self.count += 1
        self.covered += dt
        # UTC locates stages. Charges use the sampling clock of the counter
        # pair and require endpoints that agree to timestamp rounding.
        elapsed = frame.get("interval_seconds")
        clock_ok = (type(elapsed) in (int, float) and math.isfinite(elapsed)
                    and 0 < elapsed <= 2.5 * target
                    and abs(elapsed - (t1-t0)) <= .001001 and lo == t0 and hi == t1)
        if present and not clock_ok:
            self.partial["clock"] += 1
        if clock_ok:
            self.elapsed += elapsed
        point = t1 <= hi
        if point:
            self.points += 1
            self.limits.update(frame.get("root_limits", {}))
        if t0 < lo or t1 > hi:
            self.boundaries += 1
        processes = frame.get("processes", [])
        if not processes and "processes" in frame:
            self.partial["exited"] += 1
            # No endpoint for these delta counters. Keep the exit frame for timing.
            for group in ("cpu", "io", "network"):
                if group in present:
                    self.partial[group] += 1
            return
        if clock_ok and present:
            self.collect_deltas(frame, elapsed)
        cpu = frame.get("cpu", {})
        if cpu.get("tracked_cpu_complete") is False:
            self.partial["cpu"] += 1
        for category, fields in self.metrics.items():
            src = frame.get(category, {})
            for field, metric in fields.items():
                if point or field.endswith(("_per_s", "_Bps", "_Bps_estimate", "_equivalents")):
                    metric.add(src.get(field), dt)
        for category, key in (("memory", "pss_processes"), ("io", "tracked_io_processes"),
                              ("network", "tracked_tcp_fd_observed_processes")):
            fields = frame.get(category, {})
            check = {"io": "tracked_io_complete", "network": "tracked_tcp_complete"}.get(category)
            if fields.get(key, 0) < len(processes) or fields.get(check) is False:
                self.partial[category] += 1
        for disk in frame.get("io", {}).get("disks", []):
            for key in ("busy_pct", "await_ms", "queue_depth", "iops"):
                self.host_disks[disk["name"]][key].add(disk.get(key), dt)
        for key in ("host_nfs_rpc_per_s", "host_nfs_retrans_per_s"):
            self.host_nfs[key].add(frame.get("network", {}).get(key), dt)
        if not point:
            return  # Snapshot gauges belong to their own timestamp only.
        if frame.get("gpus") is None:
            self.device_missing += 1
        boards = frame.get("gpus") or []
        current = {g["uuid"] for g in boards}
        if self.board_ids is not None and self.board_ids != current:
            self.partial["devices"] += 1
        ambiguous = [g for g in boards if g.get("query_partial")]
        if ambiguous:
            self.partial["gpu_query"] += 1
            self.vram_conflict_excluded &= all(g.get("conflict_excluded") is True for g in ambiguous)
        self.board_ids = current
        if any(type(g.get("gpu_pct")) not in (int, float) or not 0 <= g["gpu_pct"] <= 100 for g in boards):
            self.partial["gpu"] += 1
        if any(g.get("tracked_vram_mib") is None or
               any(p.get("vram_mib") is None for p in g.get("processes", []))
               for g in boards):
            self.partial["vram"] += 1
        for g in boards:
            uuid = g["uuid"]
            data = self.devices[uuid]
            for key in ("tracked_vram_mib", "total_mib", "gpu_pct", "memory_activity_pct",
                        "power_w", "other_compute_processes"):
                data[key].add(g.get(key), dt)
            # PIDs may overlap. Never sum their SM percentages or count reused polls as fresh.
            stamp = g.get("process_sample_monotonic")
            age = g.get("process_sample_age_seconds")
            if self.start is not None and age is not None and t1 - age < self.start:
                data["max_pid_sm_pct"]
                data["max_pid_memory_activity_pct"]
                continue
            if stamp is not None and stamp != self.last_gpu.get(uuid):
                self.pmon[uuid] += 1
                self.last_gpu[uuid] = stamp
            for key in ("sm_pct", "memory_activity_pct"):
                observed = [p[key] for p in g.get("processes", []) if p.get(key) is not None]
                data["max_pid_" + key].add(max(observed, default=None), dt)

    def result(self):
        def export(groups):
            return {k: {f: m.result() for f, m in group.items()} for k, group in groups.items()}

        fields = export(self.metrics)
        devices = export(self.devices)
        vram = {}
        for uuid, dev in devices.items():
            vram[uuid] = {k: dev.pop(k) for k in ("tracked_vram_mib", "total_mib")}
            dev["distinct_pmon_polls"] = self.pmon[uuid] or None
        fields.update(gpu=devices, vram=vram)
        duration = self.end - self.start if self.start is not None else self.covered
        flags = []
        if self.gaps or self.covered + .001 < duration:
            flags.append("incomplete_window")
        if self.boundaries:
            flags.append("boundary_rates_estimated")
        if self.points < 3 or duration < 2 * self.interval:
            flags.append("short_window")
        if self.device_missing:
            flags.append("gpu_query_missing")
        for axis in self.partial:
            flags.append("partial_" + axis)
        if any((d["other_compute_processes"]["peak"] or 0) > 0 for d in devices.values()):
            flags.append("shared_device")
        if any(d["max_pid_sm_pct"]["samples"] < d["gpu_pct"]["samples"] for d in devices.values()):
            flags.append("partial_pid_sm")
        if not devices:
            flags.append("no_tracked_gpu_samples")
        connections = fields["network"]["tracked_tcp_connections"]["peak"]
        if connections is None:
            flags.append("tcp_visibility_unknown")
        elif connections == 0:
            flags.append("no_visible_tcp")
        io = fields["io"]
        if (io["tracked_logical_read_Bps"]["peak"] or 0) > 0 and io["tracked_observed_read_Bps"]["peak"] == 0:
            flags.append("logical_reads_without_storage_reads")
        extra = {}
        if self.evidence:
            extra["counter_evidence"] = dict.fromkeys(sorted(self.evidence), 1)
            if self.partial.get("gpu_query") and "vram" in self.evidence and self.vram_conflict_excluded:
                extra["vram_conflict_excluded"] = True
            if not self.gaps and not self.boundaries and not self.partial.get("clock") and "incomplete_window" not in flags:
                by_axis = {}
                for key, row in self.observed.items():
                    axis = {"cpu_core_s": "cpu", "gpu_board_busy_s": "gpu",
                            "io_mib": "io", "tcp_mib": "network"}[key]
                    if axis in self.evidence and row["method"] != "mixed":
                        by_axis[key] = dict(value=row["value"]/row["divisor"], unit=row["unit"],
                                            method=row["method"], covered_s=row["covered_s"], window_s=self.elapsed)
                extra["observed_monotonic"] = by_axis
        return dict(**extra, name=self.name, start=self.start, end=self.end, duration_s=duration,
                    covered_s=self.covered, intervals=self.count, snapshots=self.points,
                    boundary_intervals=self.boundaries, dropped_gaps=self.gaps,
                    root_limits=self.limits, flags=flags, partial_frames=dict(self.partial),
                    axes=fields, host_disks=export(self.host_disks),
                    host_nfs={k: m.result() for k, m in self.host_nfs.items()})


def summarize(path, stages=(), *, execution_bounds=None):
    stages = list(stages)
    windows = [Window()] + [Window(row["name"], row["start"], row["end"]) for row in stages]
    execution = None
    if execution_bounds is not None:
        start, end = execution_bounds["start"], execution_bounds["end"]
        if math.isfinite(start) and math.isfinite(end) and end > start:
            execution = Window("execution", start, end)
    gpu_queries = defaultdict(int)
    shared_observed = False
    previous = first = scope = None
    previous_evidence = {}
    pending = sorted(windows[1:], key=lambda w: w.start, reverse=True)
    active = []
    frames = 0
    with Path(path).open(encoding="utf8") as stream:
        for line in stream:
            if not line.strip():
                continue
            frame = json.loads(line)
            if "gpu_query" in frame:
                gpu_queries[frame["gpu_query"]] += 1
                if any((card.get("other_compute_processes") or 0) > 0 for card in frame.get("gpus") or ()):
                    shared_observed = True
            t = datetime.fromisoformat(frame["time_utc"]).timestamp()
            identity = (frame.get("host"), frame.get("uid"), frame.get("scope"))
            evidence = frame.get("counter_evidence")
            if not isinstance(evidence, dict):
                evidence = {}
            if previous is None:
                first, scope = t, identity
            else:
                if t <= previous or scope != identity:
                    raise ValueError("Use one monotonic, single-scope watch log")
                # Both endpoints must be produced by an evidence-aware collector.
                if evidence:
                    frame["counter_evidence"] = {k: v for k, v in evidence.items()
                                                 if type(previous_evidence.get(k)) is int and previous_evidence[k] == v}
                windows[0].add(previous, t, frame)
                if execution is not None:
                    execution.add(previous, t, frame)
                while pending and pending[-1].start < t:
                    active.append(pending.pop())
                active = [w for w in active if w.end > previous]
                for window in active:
                    window.add(previous, t, frame)
            frames += 1
            previous = t
            previous_evidence = evidence
    if not frames:
        raise ValueError("No watch frames")
    if previous > first:
        windows[0].start, windows[0].end = first, previous
    grouped = [w.result() for w in windows[1:]]
    for data, spec in zip(grouped, stages):
        for key in ("pid", "complete", "cuda_before", "cuda_after"):
            if key in spec:
                data[key] = spec[key]
    total = windows[0].result()
    result = dict(schema="bioopt.watch.2", frames=frames, host=scope[0], scope=scope[2],
                total=total, stages=grouped, review=review(total, grouped))
    if gpu_queries:
        result["gpu_query_frames"] = dict(gpu_queries)
        result["device_sharing"] = "observed_shared" if shared_observed else "unknown"
    if execution is not None:
        data = execution.result()
        data.update(unsampled_head_s=max(0., min(first, execution.end) - execution.start),
                    unsampled_tail_s=max(0., execution.end - max(previous, execution.start)),
                    observer_after_exit_s=max(0., previous - execution.end),
                    wall_minus_monotonic_s=data["duration_s"] - execution_bounds["elapsed_seconds"])
        result["execution_window"] = data
    return result


def compare(a, b):
    """Positive delta means more resource used. Never infer a speedup from utilization."""
    result = {}
    for group in ("cpu", "memory", "io", "network"):
        for key in FIELDS[group]:
            old, new = (v["axes"][group][key] for v in (a, b))
            stat = "integral" if key.endswith(("_per_s", "_Bps", "_Bps_estimate", "_equivalents")) else "peak"
            result[group + "." + key] = change(old[stat], new[stat], stat)
    result["memory.pss_byte_seconds"] = change(
        *(w["axes"]["memory"]["tracked_observed_pss_bytes"]["integral"] for w in (a, b)), "integral")
    for group, key, stat in (("vram", "tracked_vram_mib", "peak"),
                             ("gpu", "max_pid_sm_pct", "mean"),
                             ("gpu", "gpu_pct", "mean"),
                             ("gpu", "power_w", "integral")):
        for uid in a["axes"][group].keys() | b["axes"][group].keys():
            vals = [v["axes"][group].get(uid, {}).get(key, {}).get(stat) for v in (a, b)]
            result[f"{group}.{uid}.{key}"] = change(*vals, stat)
            if group == "vram":
                usage = [v["axes"][group].get(uid, {}).get(key, {}).get("integral") for v in (a, b)]
                result[f"vram.{uid}.mib_seconds"] = change(*usage, "integral")
    flags = set(a["flags"] + b["flags"])
    if a["axes"]["gpu"].keys() != b["axes"]["gpu"].keys():
        flags.add("different_device_sets")
    return dict(delta=result, flags=sorted(flags), auto_accept=False)


def compare_reports(baseline, candidate):
    """Only align stages that are complete and unambiguous in both runs."""
    result = compare(baseline["total"], candidate["total"])
    if baseline.get("host") != candidate.get("host"):
        result["flags"].append("different_hosts")
    if (baseline.get("scope") or {}).get("type") != (candidate.get("scope") or {}).get("type"):
        result["flags"].append("different_scope_types")
    groups = []
    for report in (baseline, candidate):
        group = defaultdict(list)
        for window in report["stages"]:
            group[window["name"]].append(window)
        groups.append(group)
    old, new = groups
    result.update(stages={}, unpaired_stages=[])
    for name in sorted(old.keys() | new.keys()):
        if len(old[name]) == len(new[name]) == 1 and all(
                x.get("complete", True) for x in (old[name][0], new[name][0])):
            result["stages"][name] = compare(old[name][0], new[name][0])
        else:
            result["unpaired_stages"].append(name)
    return result


def save_pair(pair, folder):
    """Attach an optional report after validation. Keep performance judgment independent."""
    paths = [pair["runs"][key].get("resources", {}).get("summary")
             for key in ("baseline", "candidate")]
    if not all(paths):
        return
    reports = [json.loads(Path(path).read_text(encoding="utf8")) for path in paths]
    target = folder / "resources.comparison.json"
    result = compare_reports(*reports)
    with target.open("x", encoding="utf8") as stream:
        json.dump(result, stream, indent=2, allow_nan=False)
        stream.write("\n")
    pair["resource_comparison"] = str(target)


def change(a, b, stat):
    return {"stat": stat, "baseline": a, "candidate": b,
            "change_pct": 100 * (b / a - 1) if a and b is not None else None}


def read_stages(path):
    if not path:
        return []
    text = Path(path).read_text(encoding="utf8")
    if text.lstrip().startswith("["):
        return json.loads(text)
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def write_summary(report, stages_path):
    """Best effort, outside the measured workload. Raw samples remain the source of truth."""
    path = Path(report["log"])
    stage_log = stages_path if stages_path.exists() else None
    if stage_log:
        report["stages"] = str(stage_log)
    try:
        stages = read_stages(stage_log)
        result = summarize(path, stages, execution_bounds=report.get("execution_bounds"))
    except (OSError, ValueError, TypeError, KeyError, OverflowError, AttributeError) as exc:
        report["summary_error"] = str(exc)
        if not stage_log:
            return
        result = summarize(path, execution_bounds=report.get("execution_bounds"))
    target = path.with_suffix(".summary.json")
    target.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf8")
    report.update(summary=str(target), flags=result["total"]["flags"])
    if "shared_device" in report["flags"] or result.get("device_sharing") == "observed_shared":
        report["device_sharing"] = "observed_shared"
    if "gpu_query_frames" in result:
        report["gpu_query_frames"] = result["gpu_query_frames"]


def review(total, stages):
    """Point to measurable follow-ups, leaving significance and equivalence to paired tests."""
    axes = total["axes"]
    flags = total["flags"]
    checks = []
    def suggest(axis, signal, test):
        checks.append(dict(axis=axis, signal=signal, test=test))
    if "shared_device" in flags:
        suggest("gpu", "other_compute_contexts", "Repeat paired timing without other compute contexts.")
    if "partial_pid_sm" in flags:
        suggest("gpu", "partial_pid_sm", "Collect a longer PID trace before attributing device idle time.")
    for uid, data in axes["vram"].items():
        peak, capacity = data["tracked_vram_mib"]["peak"], data["total_mib"]["peak"]
        if peak is not None and capacity and peak < capacity / 2:
            suggest("vram", uid, "Check kernel throughput and available memory before testing two in-flight batches.")
    if (axes["memory"]["major_faults_per_s"]["peak"] or 0) > 0:
        suggest("memory", "major_faults", "Compare warm and cold reads and bound the in-flight working set.")
    if "logical_reads_without_storage_reads" in flags:
        suggest("io", "logical_reads_without_storage_reads", "Separate cache, pipes and filesystem requests before changing storage.")
    if (axes["network"]["tracked_tcp_retrans_per_s"]["peak"] or 0) > 0:
        suggest("network", "tcp_retransmissions", "Check transfer time and retransmissions on the same route.")
    for w in sorted(stages, key=lambda r: -r["duration_s"]):
        if "short_window" in w["flags"] or "incomplete_window" in w["flags"]:
            continue
        cpu = w["axes"]["cpu"]["tracked_core_equivalents"]["mean"]
        if cpu is not None and .75 <= cpu <= 1.25 and any(
                (v["gpu_pct"]["mean"] is not None and v["gpu_pct"]["mean"] < 10)
                for v in w["axes"]["gpu"].values()):
            suggest("cpu", w["name"], "Profile CPU self-time and queue waits before increasing workers.")
            break
    return dict(hypotheses=checks, auto_accept=False)

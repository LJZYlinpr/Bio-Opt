"""Identify time exposed outside overlapping spans and evidence for each resource."""
from pathlib import Path
if __package__:
    from . import audit
    from .evaluate import metrics
else:
    import audit
    from evaluate import metrics


def ledger(path):
    data = audit.read_json(path/"inventory.json")
    root = Path(data.pop("root"))
    if not root.is_dir() or audit.inventory(root) != data:
        raise ValueError("AU source or index changed. Rescan and reconcile findings.")
    reviews = audit.read_json(path/"reviews.json")
    todo, gaps = audit.check(data, reviews)
    pending = set(todo)
    opportunities = {k: r for k, r in reviews.items()
                     if k not in pending and r["decision"] == "candidate"}
    return dict(indexed=len(reviews), pending=len(todo), manual=gaps,
                complete=bool(reviews) and not (todo or gaps), opportunities=opportunities)


def value(obj, key, stat="mean"):
    return obj.get(key, {}).get(stat)


def signals(w):
    a = w["axes"]
    cpu, mem, io, net = (a[k] for k in ("cpu", "memory", "io", "network"))
    flags = w["flags"]
    boards = {u: value(d, "gpu_pct") for u, d in a["gpu"].items()}
    cores = value(cpu, "tracked_core_equivalents")
    suggest = []
    if "shared_device" in flags:
        suggest.append("repeat_without_other_compute")
    elif boards and all(p is not None and p < 10 for p in boards.values()) and cores and cores >= .7:
        suggest.append("profile_cpu_before_gpu")
    elif any(p is not None and p >= 80 for p in boards.values()):
        suggest.append("trace_gpu_kernels_and_sync")
    elif boards and any(p is not None and p >= 10 for p in boards.values()):
        suggest.append("separate_host_work_from_gpu_wait")
    elif cores and cores >= .7:
        suggest.append("profile_cpu")
    if (value(cpu, "runnable_wait_s_per_s") or 0) > .25:
        suggest.append("compare_thread_limits")
    if (value(mem, "major_faults_per_s") or 0) > 0:
        suggest.append("inspect_working_set")
    if (value(net, "tracked_tcp_retrans_per_s") or 0) > 0:
        suggest.append("inspect_network_retransmits")
    if any((value(io, key) or 0) > 0 for key in ("tracked_observed_read_Bps", "tracked_observed_write_Bps")):
        suggest.append("compare_storage_and_logical_io")
    if any((value(d, "tracked_vram_mib", "peak") or 0) > .85*(value(d, "total_mib", "peak") or float("inf"))
           for d in a["vram"].values()):
        suggest.append("inspect_live_gpu_buffers")
    return dict(cpu=cores, gpu=boards,
                vram={u: value(d, "tracked_vram_mib", "peak") for u, d in a["vram"].items()},
                memory=value(mem, "tracked_observed_pss_bytes", "peak"),
                io={k: value(io, k) for k in ("tracked_logical_read_Bps", "tracked_observed_read_Bps",
                                             "tracked_observed_write_Bps")},
                network={k: value(net, k) for k in ("tracked_tcp_connections",
                         "tracked_tcp_rx_Bps_estimate", "tracked_tcp_tx_Bps_estimate")}), suggest


def diagnose(report, window=None):
    if report.get("schema") != "bioopt.watch.2":
        raise ValueError("Expected a Watch v2 summary. Convert raw JSONL with watch-report.")
    base, spans = report["total"], report["stages"]
    if window:
        windows = [s for s in spans if s["name"] == window]
        if len(windows) != 1:
            raise ValueError("Expected exactly one named parent window")
        base = windows[0]
        spans = [s for s in spans if s["name"].startswith(window+"/")]
        if any(s["start"] < base["start"] or s["end"] > base["end"] for s in spans):
            raise ValueError("Stage outside parent")
    if not spans:
        spans = [base]
    if len({s["name"] for s in spans}) != len(spans):
        raise ValueError("Use unique stage names or select a single run with --window")
    # Half-open intervals, split by all endpoints. Do not add concurrent work twice.
    events = []
    for i, s in enumerate(spans):
        if s["start"] is not None and s["end"] is not None:
            events.extend([(s["start"], 1, i), (s["end"], -1, i)])
    exclusive, active, prev = [0.] * len(spans), set(), None
    for t, kind, i in sorted(events):
        if len(active) == 1:
            exclusive[next(iter(active))] += t-prev
        (active.add if kind == 1 else active.discard)(i)
        prev = t
    rows = []
    for s, alone in zip(spans, exclusive):
        axes, actions = signals(s)
        flags = s["flags"]
        ok = (s.get("complete", True) and not {"short_window", "incomplete_window",
              "shared_device"} & set(flags) and s["duration_s"] > 0)
        rows.append(dict(name=s["name"].removeprefix(window+"/") if window else s["name"],
                         seconds=s["duration_s"], exclusive_s=alone, axes=axes, flags=flags,
                         costs=dict(metrics(s), wall_s=alone),
                         usable=bool(ok), tests=actions if ok else ["measure_again"]))
    rows.sort(key=lambda r: (not r["usable"], -r["exclusive_s"], r["name"]))
    return dict(window=base["name"], elapsed_s=base["duration_s"], flags=base["flags"], stages=rows,
                caution="Unshared host time is a screening signal, not a measured speedup or critical path.")

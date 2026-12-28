"""Screen trusted evaluator receipts. This never grants independent review or Silver status."""
import json
import math
from pathlib import Path
from statistics import median

METRICS = ("wall_s", "cpu_core_s", "gpu_board_busy_s", "pss_mib", "vram_mib", "io_mib", "tcp_mib")


COUNTER_AXIS = {"cpu_core_s": "cpu", "pss_mib": "memory", "io_mib": "io",
                "tcp_mib": "network", "gpu_board_busy_s": "gpu", "vram_mib": "vram"}


RATE_UNITS = {
    "cpu_core_s": ("core_s", {"ticks"}),
    "io_mib": ("MiB", {"bytes"}),
    "tcp_mib": ("MiB", {"bytes"}),
    "gpu_board_busy_s": ("board_s", {"board_pct_interval"}),
}


COST_VERSION = dict(cpu_core_s=3, io_mib=3, tcp_mib=3, gpu_board_busy_s=2, pss_mib=1, vram_mib=1)


def valid(v):
    return type(v) in (int, float) and math.isfinite(v) and v >= 0


def policy(config):
    if set(config) - {"attempts", "objective", "min_gain_pct", "caps", "pareto"}:
        raise ValueError("Unknown AO policy setting")
    c = dict({"objective": "wall_s", "min_gain_pct": 0, "caps": {}, "pareto": []}, **config)
    if type(c.get("attempts")) is not int or c["attempts"] < 1:
        raise ValueError("Set a positive integer attempts budget")
    if not valid(c["min_gain_pct"]) or c["min_gain_pct"] >= 100:
        raise ValueError("min_gain_pct must be in [0,100)")
    if not isinstance(c["caps"], dict) or not isinstance(c["pareto"], list):
        raise ValueError("Use a caps object and a pareto list")
    if not all(valid(v) for v in c["caps"].values()) or any(
            key not in METRICS for key in [c["objective"], *c["caps"], *c["pareto"]]):
        raise ValueError(f"Expected nonnegative caps and metrics in {METRICS}")
    return c


def metrics(w):
    """Treat insufficient counter coverage as unknown, including under hard caps."""
    a, flags = w["axes"], set(w["flags"])
    result = {}
    if not valid(w.get("duration_s")) or w["duration_s"] == 0 or flags & {"short_window", "incomplete_window"}:
        return result
    def get(group, key, stat="integral"):
        field = group.get(key, {})
        v = field.get(stat)
        if field.get("covered_s", 0) >= .9*w["duration_s"] and valid(v):
            return v
        return None
    cpu = get(a["cpu"], "tracked_core_equivalents")
    if cpu is not None and "partial_cpu" not in flags:
        result["cpu_core_s"] = cpu
    pss = get(a["memory"], "tracked_observed_pss_bytes", "peak")
    if pss is not None and "partial_memory" not in flags:
        result["pss_mib"] = pss / 2**20
    if a["gpu"] and not flags & {"shared_device", "gpu_query_missing", "partial_gpu_query", "partial_devices"}:
        busy = [get(d, "gpu_pct") for d in a["gpu"].values()]
        peaks = [get(d, "tracked_vram_mib", "peak") for d in a["vram"].values()]
        if "partial_gpu" not in flags and None not in busy:
            result["gpu_board_busy_s"] = sum(busy)/100
        if "partial_vram" not in flags and peaks and None not in peaks:
            result["vram_mib"] = max(peaks)
    for group, metric, keys in (
        ("io", "io_mib", ("tracked_observed_read_Bps", "tracked_observed_write_Bps")),
        ("network", "tcp_mib", ("tracked_tcp_rx_Bps_estimate", "tracked_tcp_tx_Bps_estimate")),
    ):
        if "partial_"+group in flags or (group == "network" and flags & {"no_visible_tcp", "tcp_visibility_unknown"}):
            continue
        values = [get(a[group], k) for k in keys]
        if None not in values:
            result[metric] = sum(values)/2**20
    # Legacy values still display in receipts. Only certified observations
    # may contribute to a new gate or a mixed resource frontier.
    for name in RATE_UNITS:
        measured = monotonic_value(w, name, full=True)
        if name in result and measured is not None:
            result[name] = measured
        elif monotonic_value(w, name, full=False) is not None:
            result.pop(name, None)
    return result


def confirmed(evidence, key, version=1):
    value = evidence.get(key) if isinstance(evidence, dict) else None
    return type(value) is int and value == version


def monotonic_value(w, name, *, full):
    if not confirmed(w.get("counter_evidence"), COUNTER_AXIS[name]):
        return None
    if set(w["flags"]) & {"incomplete_window", "partial_clock", "boundary_rates_estimated"}:
        return None
    totals = w.get("observed_monotonic")
    row = totals.get(name) if isinstance(totals, dict) else None
    if not isinstance(row, dict):
        return None
    unit, methods = RATE_UNITS[name]
    if row.get("unit") != unit or type(row.get("method")) is not str or row["method"] not in methods:
        return None
    covered, span, value = row.get("covered_s"), row.get("window_s"), row.get("value")
    if not all(valid(x) for x in (covered, span, value, w.get("duration_s"))):
        return None
    if name == "cpu_core_s" and not confirmed(w.get("counter_evidence"), "cpu_high_water"):
        return None
    if (name in ("io_mib", "tcp_mib") and "partial_" + COUNTER_AXIS[name] in w["flags"]
            and not confirmed(w.get("counter_evidence"), "byte_high_water")):
        return None
    count = w.get("intervals")
    if type(count) is not int or count < 1 or abs(w["duration_s"] - span) > .001001*count:
        return None
    # Both values sum the same monotonic seconds. Allow serialization
    # roundoff, never a missing interval as part of a complete charge.
    same_span = math.isclose(covered, span, rel_tol=1e-12, abs_tol=1e-12)
    if not (covered > 0 and span > 0 and w["duration_s"]):
        return None
    if not same_span and (full or covered > span or "partial_" + COUNTER_AXIS[name] not in w["flags"]):
        return None
    return value


def observed_bounds(w):
    """Only trusted measurements may disprove a cap. Missing evidence never can."""
    axes, flags = w["axes"], set(w["flags"])
    evidence = w.get("counter_evidence")
    if not valid(w.get("duration_s")) or not w["duration_s"]:
        return {}
    out = {}
    for key in RATE_UNITS:
        if key == "gpu_board_busy_s" and flags & {"shared_device", "partial_gpu_query"}:
            continue
        if key == "tcp_mib" and flags & {"no_visible_tcp", "tcp_visibility_unknown"}:
            continue
        value = monotonic_value(w, key, full=False)
        if value is not None:
            out[key] = value
    if confirmed(evidence, "memory") and "partial_memory" in flags:
        peak = axes["memory"].get("tracked_observed_pss_bytes", {}).get("peak")
        if valid(peak):
            out["pss_mib"] = peak / 2**20
    if (confirmed(evidence, "vram") and "shared_device" not in flags
            and ("partial_gpu_query" not in flags or w.get("vram_conflict_excluded") is True)):
        peaks = [d.get("tracked_vram_mib", {}).get("peak") for d in axes["vram"].values()]
        peak = max((v for v in peaks if valid(v)), default=None)
        if peak is not None:
            out["vram_mib"] = peak
    return out


def observations(run, bounds=None, required=(), certified=None):
    out = {"wall_s": run["elapsed_seconds"]}
    resources = run.get("resources", {})
    if not resources.get("summary") or resources.get("status") != "complete":
        return out, None, ["watch_unavailable"]
    try:
        w = json.loads(Path(resources["summary"]).read_text(encoding="utf8"))["total"]
        out.update(metrics(w))
        if bounds is not None:
            bounds.update({k: v for k, v in observed_bounds(w).items() if k not in out})
        flags = list(w["flags"])
        evidence = w.get("counter_evidence")
        for key, axis in COUNTER_AXIS.items():
            if confirmed(evidence, axis) and (key not in RATE_UNITS or monotonic_value(w, key, full=False) is not None):
                if certified is not None and key in out:
                    certified.add(key)
            elif key in required:
                flags.append("coverage_unverified:" + key)
        return out, sorted(w["axes"]["gpu"]), flags
    except (TypeError, KeyError, OSError, ValueError, AttributeError):
        return out, None, ["watch_unavailable"]


def evaluate(receipt, config):
    conf = policy(config)
    key = conf["objective"]
    result = dict(candidate=receipt.get("candidate_id"), status=receipt["status"], objective=key,
                  auto_accept=False, formal_tier=None, pairs=[], cost_evidence={})
    def finish(decision, reason):
        return dict(result, decision=decision, reason=reason)
    if receipt["status"] in {"pass", "performance_failed"} and key == "wall_s":
        from bioopt.studio.policy import policy_guidance
        _, trigger = policy_guidance("G1", [dict(kind="last_comparison", receipt_status=receipt["status"],
                                                 summary=receipt.get("summary"))])
        result["studio"] = trigger
        if trigger["policy_triggered"]:
            result["next_step"] = "obtain_profile_then_test_one_remaining_cost"
    if receipt["status"] != "pass":
        status = receipt["status"]
        return finish("reject" if status in {"performance_failed", "validation_failed", "input_changed"}
                      else "defer", status)
    pairs = receipt["pairs"]
    if (len(pairs) != receipt["warmups"] + receipt["repeats"] or
            any(p.get("warmup") != (i < receipt["warmups"]) for i, p in enumerate(pairs))):
        return finish("defer", "incomplete_pairs")
    pending = None
    verified = set(COUNTER_AXIS)
    for p in pairs:
        if any(p["runs"].get(label, {}).get("status") != 0 for label in ("baseline", "candidate", "validate")):
            return finish("reject", "unverified_pair")
        if p["warmup"]:
            continue
        a, da, fa = observations(p["runs"]["baseline"], required=(key,))
        bounds = {}
        certified = set()
        b, db, fb = observations(p["runs"]["candidate"], bounds, {key, *conf["caps"]}, certified)
        verified.intersection_update(certified)
        flags = sorted(set(fa + fb))
        result["pairs"].append(dict(baseline=a, candidate=b, flags=flags))
        missing = [f.split(":", 1)[1] for f in flags if f.startswith("coverage_unverified:")]
        if missing:
            pending = pending or "coverage_unverified:" + missing[0]
        if bounds:
            result["pairs"][-1]["candidate_observed_lower_bounds"] = bounds
        if not valid(a.get("wall_s")) or not valid(b.get("wall_s")) or min(a["wall_s"], b["wall_s"]) <= 0:
            return finish("defer", "bad_time")
        for name, bound in conf["caps"].items():
            # Preserve legacy readings, but do not use them in either direction.
            if "coverage_unverified:" + name in fb:
                continue
            if name not in b:
                if name in bounds and bounds[name] > bound:
                    return finish("reject", "resource_cap:"+name)
                pending = pending or "missing_cap_measurement:"+name
            elif b[name] > bound:
                return finish("reject", "resource_cap:"+name)
        if da != db or "shared_device" in flags:
            pending = pending or "device_mismatch_or_shared"
        if key not in a or key not in b or a[key] <= 0:
            pending = pending or "objective_unmeasured_or_zero"
    if pending:
        if any(f.startswith("coverage_unverified:") for row in result["pairs"] for f in row["flags"]):
            result["next_step"] = "remeasure_with_current_watch_for_requested_resources"
        return finish("defer", pending)
    rows = result["pairs"]
    if len(rows) < 2:
        return finish("defer", "repeat_in_reverse_order")
    if {tuple(p["order"]) for p in pairs if not p["warmup"]} != {
            ("baseline", "candidate"), ("candidate", "baseline")}:
        return finish("defer", "unbalanced_order")
    gains = [100*(1-p["candidate"][key]/p["baseline"][key]) for p in rows]
    result["gains_pct"] = gains
    result["median_gain_pct"] = median(gains)
    result["costs"] = {k: median(p["candidate"][k] for p in rows) for k in METRICS
                       if all(k in p["candidate"] for p in rows)}
    result["cost_evidence"] = {k: COST_VERSION[k] for k in sorted(verified)}
    for metric in conf["pareto"]:
        if metric in COUNTER_AXIS and metric not in verified:
            result["costs"].pop(metric, None)
            result.setdefault("unverified_pareto", []).append(metric)
    if median(gains) <= 0:
        return finish("reject", "no_median_gain")
    if median(gains) < conf["min_gain_pct"]:
        return finish("reject", "below_minimum")
    if sum(g > 0 for g in gains) <= len(rows)/2:
        return finish("defer", "inconsistent_pairs")
    if any({"watch_unavailable", "incomplete_window"} & set(x["flags"]) for x in rows):
        return finish("defer", "check_unobserved_contention")
    return finish("review", "confirm_on_independent_workload")


def frontier(results, config):
    """Compare only measured costs from the same frozen campaign."""
    axes = list(dict.fromkeys([config["objective"], *config["pareto"]]))
    # Plain historical arrays still sort supplied numbers. Any new evaluation
    # switches the entire comparison to verified costs, independent of order.
    rows = list(results)
    strict = any("cost_evidence" in row for row in rows)
    def covered(row, key):
        if not strict or key == "wall_s":
            return True
        return confirmed(row.get("cost_evidence"), key, COST_VERSION[key])
    eligible = [r for r in rows if r["decision"] == "review"
                and all(k in r["costs"] and covered(r, k) for k in axes)]
    def dominates(x, y):
        return (all(x["costs"][k] <= y["costs"][k] for k in axes)
                and any(x["costs"][k] < y["costs"][k] for k in axes))
    return [x["candidate"] for x in eligible if not any(dominates(y, x) for y in eligible)]

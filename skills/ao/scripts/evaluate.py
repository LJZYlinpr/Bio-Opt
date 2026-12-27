"""Screen trusted evaluator receipts. This never grants independent review or Silver status."""
import json
import math
from pathlib import Path
from statistics import median

METRICS = ("wall_s", "cpu_core_s", "gpu_board_busy_s", "pss_mib", "vram_mib", "io_mib", "tcp_mib")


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
    if flags & {"short_window", "incomplete_window"}:
        return result
    def get(group, key, stat="integral"):
        field = group.get(key, {})
        v = field.get(stat)
        if field.get("covered_s", 0) >= .9*w["duration_s"] and valid(v):
            return v
        return None
    cpu = get(a["cpu"], "tracked_core_equivalents")
    if cpu is not None:
        result["cpu_core_s"] = cpu
    pss = get(a["memory"], "tracked_observed_pss_bytes", "peak")
    if pss is not None and "partial_memory" not in flags:
        result["pss_mib"] = pss / 2**20
    if a["gpu"] and not flags & {"shared_device", "gpu_query_missing"}:
        busy = [get(d, "gpu_pct") for d in a["gpu"].values()]
        peaks = [get(d, "tracked_vram_mib", "peak") for d in a["vram"].values()]
        if None not in busy:
            result["gpu_board_busy_s"] = sum(busy)/100
        if peaks and None not in peaks:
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
    return result


def observations(run):
    out = {"wall_s": run["elapsed_seconds"]}
    resources = run.get("resources", {})
    if not resources.get("summary") or resources.get("status") != "complete":
        return out, None, ["watch_unavailable"]
    try:
        w = json.loads(Path(resources["summary"]).read_text(encoding="utf8"))["total"]
        out.update(metrics(w))
        return out, sorted(w["axes"]["gpu"]), w["flags"]
    except (TypeError, KeyError, OSError, ValueError, AttributeError):
        return out, None, ["watch_unavailable"]


def evaluate(receipt, config):
    conf = policy(config)
    key = conf["objective"]
    result = dict(candidate=receipt.get("candidate_id"), status=receipt["status"], objective=key,
                  auto_accept=False, formal_tier=None, pairs=[])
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
    for p in pairs:
        if any(p["runs"].get(label, {}).get("status") != 0 for label in ("baseline", "candidate", "validate")):
            return finish("reject", "unverified_pair")
        if p["warmup"]:
            continue
        a, da, fa = observations(p["runs"]["baseline"])
        b, db, fb = observations(p["runs"]["candidate"])
        flags = sorted(set(fa + fb))
        result["pairs"].append(dict(baseline=a, candidate=b, flags=flags))
        if not valid(a.get("wall_s")) or not valid(b.get("wall_s")) or min(a["wall_s"], b["wall_s"]) <= 0:
            return finish("defer", "bad_time")
        for name, bound in conf["caps"].items():
            if name not in b:
                return finish("defer", "missing_cap_measurement:"+name)
            if b[name] > bound:
                return finish("reject", "resource_cap:"+name)
        if da != db or "shared_device" in flags:
            return finish("defer", "device_mismatch_or_shared")
        if key not in a or key not in b or a[key] <= 0:
            return finish("defer", "objective_unmeasured_or_zero")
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
    eligible = [r for r in results if r["decision"] == "review" and all(k in r["costs"] for k in axes)]
    def dominates(x, y):
        return (all(x["costs"][k] <= y["costs"][k] for k in axes)
                and any(x["costs"][k] < y["costs"][k] for k in axes))
    return [x["candidate"] for x in eligible if not any(dominates(y, x) for y in eligible)]

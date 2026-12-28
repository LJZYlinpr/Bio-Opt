"""In-memory counter and policy tests. Never call ss, a driver, or enumerate /proc."""
from concurrent.futures import Future
import json
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from bioopt import monitor as m
from bioopt.optimizer.evaluate import evaluate, metrics
from bioopt.watch_report import Window


class FakePool:
    def submit(self, fn, *args):
        assert fn is m.tcp_counters
        f = Future()
        f.set_result(fn(*args))
        return f


def monitor():
    a = m.Monitor.__new__(m.Monitor)
    a.__dict__.update(uid=42, args=SimpleNamespace(interval=.125, user="mock"),
                      cpu_only=True, pool=FakePool(), selector=SimpleNamespace(select=lambda x: x, roots=set()),
                      ss="mock", smi=None, host="mock", interface=None, link_mbps=None,
                      logical_cpus=1, disks=set(), previous=None, pss_peak=None, pmon_future=None,
                      pmon_sample=None, pmon_started=1000., nfs_previous=None, project_mode=True,
                      scope={"type": "project"})
    return a


def samples(change="", count=13, step=0, tick_step=1):
    a = monitor()
    result = []
    for i in range(count):
        edit = i == 4
        task = m.Task("mock", 0, "R", i*tick_step, 50, 2, 1024, 0, 1, 0)
        birth = 100 if (edit and change == "reused") or (i >= 4 and change == "restart") else 90
        delta = 3*tick_step if i >= 4 and change == "clock" else 0
        other = task._replace(started=birth, ticks=i*tick_step-delta)
        if change in ("rebound", "twice", "gap_reset", "new_pid"):
            reset = i == 8 or (change == "twice" and i == 10)
            other = other._replace(ticks=0 if reset else i*tick_step)
            if change == "new_pid" and i >= 8:
                other = other._replace(started=92, ticks=(i-8)*tick_step)
        left, right = 10, 20
        if change == "alternating":
            left, right = (None, 11) if i % 2 else (15, None)
        if change == "pss" and edit:
            right = None
        procs = {7: m.Process(task, left, "p"), 8: m.Process(other, right, "q")}
        if (edit and change == "vanish") or (change == "gap_reset" and i == 7):
            procs.pop(8)
        if change == "zero":
            procs = {k: p._replace(pss=0) for k, p in procs.items()}
        if change == "mixed":
            procs[9] = m.Process(task._replace(started=200, ticks=0 if edit else i*tick_step), 1, "r")
        threads = {(k, p.task.started, k+10*j, p.task.started+j): p.task
                   for k, p in procs.items() for j in range(2)}
        last = list(threads)[-1]
        if change == "lost" and edit:
            threads.pop(last)
        io = {k: (0, 0, 0, 0, 0, 0, 0) for k in threads}
        io[next(iter(io))] = (step*i, 0, 0, 0, 0, 0, 0)
        if change == "one" and edit:
            io[last] = (None, 0, 0, 0, 0, 0, 0)
        if change == "reset":
            io[last] = (0, 100 if i < 4 else 50, 0, 0, 0, 0, 0)
        if change == "full_pid" and edit:
            for k in io:
                if k[0] == 8:
                    io[k] = (None,)*7
        tcp = f"uid:42 ino:19 sk:9\n bytes_received:{i*step} bytes_acked:0"
        flow = "uid:42 ino:20 sk:10\n bytes_received:10 bytes_acked:0"
        if edit and change == "missing":
            flow = flow.replace(" bytes_acked:0", "")
        if edit and change == "cookie":
            flow = flow.replace(" sk:10", "")
        if change == "rollback" and i >= 4:
            flow = flow.replace("received:10", "received:2")
        if not (edit and change == "close"):
            tcp += "\n" + flow
        if change == "no_tcp":
            tcp = ""
        if edit and change == "query":
            tcp = None
        fd = ({"19", "20"}, 1 if edit and change == "fd" else len(procs))
        with patch.object(m, "command", return_value=tcp), \
             patch.object(m.time, "monotonic", return_value=80+i/8), \
             patch.object(m, "user_tasks", return_value=({}, {})), \
             patch.object(m, "process_details", return_value=(procs, threads, io)), \
             patch.object(m, "host_counters", return_value=(None, {}, {}, None)), \
             patch.object(m, "task_socket_inodes", return_value=fd), \
             patch.object(m.metrics, "nfs_counters", return_value=None):
            result.append(a.sample())
    return result[1:]


def window(frames):
    w = Window()
    for i, frame in enumerate(frames):
        w.add(i/8, (i+1)/8, frame)
    return w.result()


def decision(summaries, *, objective="wall_s", baseline=None, pareto=(), **caps):
    def arm(index, t):
        return dict(status=0, elapsed_seconds=t, resources=dict(summary=str(index), status="complete"))
    rows = []
    for i, order in enumerate([["baseline", "candidate"], ["candidate", "baseline"]]):
        runs = dict(baseline=arm(i if baseline is None else 2, 2), candidate=arm(i, 1), validate={"status": 0})
        rows.append(dict(warmup=False, order=order, runs=runs))
    receipt = dict(status="pass", warmups=0, repeats=2, pairs=rows)
    if isinstance(summaries, dict):
        summaries = [summaries]*2
    if baseline is not None:
        summaries = [*summaries, baseline]
    def read(path, **kwargs):
        return json.dumps({"total": summaries[int(str(path))]})
    with patch.object(Path, "read_text", read):
        return evaluate(receipt, dict(attempts=1, caps=caps, objective=objective, pareto=list(pareto)))


def boards(change=""):
    sampler = monitor()
    procs = {i: SimpleNamespace(name="p", task=SimpleNamespace(started=i)) for i in (1, 2, 3)}
    frames = []
    for j in range(12):
        devices = "0,A,dev,20,10,600,1000,50\n1,B,dev,30,20,200,1000,45"
        apps = "A,1,100\nA,2,200\nB,3,250"
        if j == 3:
            if change == "busy":
                devices = devices.replace(",dev,30,", ",dev,N/A,")
            if change == "vram":
                apps = apps.replace("A,2,200", "A,2,N/A")
            if change == "shared":
                apps += "\nA,5,50"
            if change == "lost":
                apps = apps.replace("\nB,3,250", "")
            if change == "duplicate":
                apps += "\nB,3,250"
            if change == "unmapped":
                apps += "\nC,1,800"
            if change == "failed":
                apps = None
        with patch.object(m, "command", side_effect=[devices, apps]):
            raw = m.gpu_counters("mock")
        rows = sampler.gpu_rows(raw, procs, 30+j/8)
        frames.append(dict(gpus=rows, target_interval_seconds=.125, interval_seconds=.125, counter_evidence={"gpu": 1, "vram": 1}))
    return frames


class Coverage(TestCase):
    def test_zero_and_missing(self):
        complete = window(samples())
        self.assertEqual(metrics(complete)["io_mib"], 0)
        self.assertEqual(metrics(complete)["tcp_mib"], 0)
        self.assertEqual(decision(complete, io_mib=0, tcp_mib=0)["decision"], "review")
        none = window(samples("no_tcp"))
        self.assertNotIn("tcp_mib", metrics(none))
        self.assertEqual(decision(none, tcp_mib=0)["decision"], "defer")

    def test_thread_and_flow_endpoints(self):
        for axis, metric, variants in [
            ("io", "io_mib", ["one", "full_pid", "lost", "reset", "reused"]),
            ("network", "tcp_mib", ["missing", "close", "cookie", "fd", "rollback", "query", "reused"])
        ]:
            for variant in variants:
                with self.subTest(variant=variant, metric=metric):
                    frames = samples(variant)
                    summary = window(frames)
                    self.assertNotIn(metric, metrics(summary))
                    self.assertIn("partial_" + axis, summary["flags"])
                    self.assertEqual(decision(summary, **{metric: 0})["decision"], "defer")
                    self.assertEqual(decision(summary)["decision"], "review")
                    self.assertIn(metric, metrics(window(frames[:3])))
                    self.assertIn(metric, metrics(window(frames[5:])))
                    expected = 1 if variant in ("rollback", "reset") else 2
                    self.assertEqual(summary["partial_frames"][axis], expected)

    def test_known_subset_is_never_a_pass(self):
        for variant, key in (("one", "io_mib"), ("fd", "tcp_mib"), ("close", "tcp_mib")):
            result = window(samples(variant, step=2**20))
            low = decision(result, **{key: 11})
            self.assertEqual(low["decision"], "reject")
            self.assertEqual(low["pairs"][0].get("candidate_observed_lower_bounds", {}).get(key), 12)
            self.assertNotIn(key, low["pairs"][0]["candidate"])
            self.assertEqual(decision(result, **{key: 12})["decision"], "defer")
            self.assertNotIn(key, decision(result)["costs"])

    def test_reject_wins_in_either_order(self):
        unknown = window(samples("one"))
        over = window(samples("one", step=2**20))
        for order in ([unknown, over], [over, unknown]):
            self.assertEqual(decision(order, io_mib=1)["decision"], "reject")
        for caps in (dict(io_mib=15, tcp_mib=1), dict(tcp_mib=1, io_mib=15)):
            self.assertEqual(decision(over, **caps)["decision"], "reject")

    def test_visible_subset_of_links(self):
        with patch.object(Path, "iterdir", return_value=[1, 2]), \
             patch.object(m, "link_target", side_effect=[Path("socket:[522]"), None]):
            self.assertEqual(m.task_socket_inodes([7]), ({"522"}, 0))

    def test_multiboard(self):
        clean = window(boards())
        self.assertEqual(metrics(clean)["vram_mib"], 300)
        self.assertEqual(metrics(clean)["gpu_board_busy_s"], .75)
        self.assertEqual(decision(clean, vram_mib=300)["decision"], "review")
        self.assertEqual(decision(clean, vram_mib=299)["decision"], "reject")
        broken = boards("vram")
        incomplete = window(broken)
        self.assertNotIn("vram_mib", metrics(incomplete))
        self.assertEqual(metrics(incomplete)["gpu_board_busy_s"], .75)
        self.assertEqual(decision(incomplete, vram_mib=300)["decision"], "defer")
        self.assertEqual(decision(incomplete, vram_mib=299)["decision"], "reject")
        self.assertEqual(metrics(window(broken[4:]))["vram_mib"], 300)
        busy = window(boards("busy"))
        self.assertNotIn("gpu_board_busy_s", metrics(busy))
        self.assertEqual(metrics(busy)["vram_mib"], 300)
        self.assertEqual(decision(busy, gpu_board_busy_s=.8)["decision"], "defer")
        self.assertEqual(decision(busy, gpu_board_busy_s=.3)["decision"], "reject")

    def test_devices_and_sharing(self):
        for variant in ["lost", "failed", "unmapped", "duplicate", "shared"]:
            with self.subTest(variant=variant):
                report = window(boards(variant))
                self.assertNotIn("gpu_board_busy_s", metrics(report))
                self.assertNotIn("vram_mib", metrics(report))
                self.assertEqual(decision(report, vram_mib=350)["decision"], "defer")
                self.assertEqual(decision(report, vram_mib=1)["decision"],
                                 "defer" if variant == "shared" else "reject")

    def test_legacy_frames(self):
        frames = samples()
        for frame in frames:
            frame.pop("counter_evidence", None)
            frame["io"].pop("tracked_io_complete", None)
            frame["network"].pop("tracked_tcp_complete", None)
        w = window(frames)
        self.assertEqual(decision(w)["decision"], "review")
        self.assertEqual(metrics(w)["io_mib"], 0)
        out = decision(w, io_mib=0, tcp_mib=0)
        self.assertEqual(out["decision"], "defer")
        self.assertTrue(out["next_step"].startswith("remeasure"))

    def test_recovery_and_clipping(self):
        frames = samples("one", step=2**20)
        w = Window("clip", .375, 1.36)
        for i, frame in enumerate(frames):
            w.add(i/8, (i+1)/8, frame)
        report = w.result()
        self.assertIn("boundary_rates_estimated", report["flags"])
        self.assertEqual(decision(report, io_mib=1)["decision"], "defer")
        self.assertEqual(decision(window(frames[5:]), io_mib=1)["decision"], "reject")

    def test_missing_field_does_not_invent_a_positive_delta(self):
        frames = samples("missing", step=0)
        self.assertEqual(window(frames)["axes"]["network"]["tracked_tcp_rx_Bps_estimate"]["integral"], 0)
        frames = samples("cookie", step=0)
        self.assertEqual(decision(window(frames), tcp_mib=0)["decision"], "defer")
        for tcp in ["uid:42 ino:1 sk:1", "uid:42 ino:1 bytes_received:23 bytes_acked:5"]:
            with patch.object(m, "command", return_value=tcp):
                flow = next(iter(m.tcp_counters("mock", 42).values()))
                self.assertEqual(flow[:2], (None, None))

    def test_partial_core_time_known_excess(self):
        for cause, ticks in (("restart", 23), ("vanish", 22), ("clock", 21), ("mixed", 36)):
            with self.subTest(cause=cause):
                frames = samples(cause)
                w = window(frames)
                self.assertIn("partial_cpu", w["flags"])
                self.assertNotIn("cpu_core_s", metrics(w))
                self.assertIn("cpu_core_s", metrics(window(frames[6:])))
                lower = w["observed_monotonic"]["cpu_core_s"]["value"]
                self.assertEqual(lower, ticks/m.TICKS)
                self.assertEqual(decision(w, cpu_core_s=lower)["decision"], "defer")
                self.assertEqual(decision(w, cpu_core_s=lower-.00001)["decision"], "reject")
                clean = window(samples(tick_step=3))
                self.assertEqual(decision(w, objective="cpu_core_s", baseline=clean)["decision"], "defer")
                self.assertEqual(decision(clean, objective="cpu_core_s", baseline=w)["decision"], "defer")
                self.assertNotIn("cpu_core_s", decision(w)["costs"])

    def test_exact_tick_time(self):
        frames = samples("clock")
        w = Window()
        for i, frame in enumerate(frames):
            w.add(i*.18, (i+1)*.18, frame)
        self.assertNotIn("observed_monotonic", w.result())
        self.assertEqual(decision(w.result(), cpu_core_s=0)["decision"], "defer")
        clipped = Window("clip", .01, 1.49)
        for i, frame in enumerate(frames):
            clipped.add(i/8, (i+1)/8, frame)
        self.assertNotIn("observed_monotonic", clipped.result())
        self.assertEqual(decision(clipped.result(), cpu_core_s=19/m.TICKS)["decision"], "defer")

    def test_pss_never_adds_disjoint_peaks(self):
        for variant, expected in (("pss", 30), ("alternating", 15)):
            w = window(samples(variant))
            self.assertIn("partial_memory", w["flags"])
            self.assertNotIn("pss_mib", metrics(w))
            low = decision(w, pss_mib=(expected-1)/2**20)
            self.assertEqual(low["decision"], "reject")
            self.assertEqual(low["pairs"][0]["candidate_observed_lower_bounds"]["pss_mib"], expected/2**20)
            self.assertEqual(decision(w, pss_mib=expected/2**20)["decision"], "defer")
        zero = window(samples("zero", tick_step=0))
        self.assertEqual(decision(zero, cpu_core_s=0, pss_mib=0)["decision"], "review")

    def test_mixed_reduction_cannot_upgrade_raw_frames(self):
        from bioopt.watch_report import summarize
        from datetime import datetime, timezone
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as root:
            path = Path(root)/"watch.jsonl"
            for pos in (-1, 0, 6, 11, None):
                frames = samples()
                for i, frame in enumerate(frames):
                    frame["time_utc"] = datetime.fromtimestamp(i/8, timezone.utc).isoformat()
                    if pos == -1 or pos == i:
                        frame.pop("counter_evidence")
                path.write_text("".join(json.dumps(f)+"\n" for f in frames))
                w = summarize(path)["total"]
                self.assertEqual("counter_evidence" in w, pos is None)
                self.assertEqual(decision(w, io_mib=0)["decision"], "review" if pos is None else "defer")
                self.assertEqual(decision(w)["decision"], "review")

    def test_coverage_proof_is_per_axis(self):
        w = window(samples())
        clean = window(samples(tick_step=3))
        for version in (None, {}, [], True, False, "1", 1., 2):
            w["counter_evidence"]["cpu"] = version
            self.assertEqual(decision(w, cpu_core_s=50)["decision"], "defer")
            self.assertEqual(decision(w, io_mib=0)["decision"], "review")
            self.assertEqual(decision(w, objective="cpu_core_s", baseline=clean)["decision"], "defer")
            self.assertEqual(decision(w, objective="wall_s", baseline=clean)["decision"], "review")
        w["counter_evidence"]["cpu"] = 1
        self.assertEqual(decision(w, objective="cpu_core_s", baseline=clean)["decision"], "review")
        self.assertEqual(decision(w, cpu_core_s=50)["decision"], "review")

    def test_mixed_frontier(self):
        from bioopt.optimizer.evaluate import frontier
        w = window(samples())
        fresh = dict(decision(w), candidate="fresh")
        w.pop("counter_evidence")
        old = dict(candidate="old", decision="review", costs={"wall_s": .5, "io_mib": 0})
        uncertified = dict(decision(w, pareto=["io_mib"]), candidate="reread")
        self.assertEqual(uncertified["decision"], "review")
        self.assertIn("io_mib", uncertified["pairs"][0]["candidate"])
        self.assertNotIn("io_mib", uncertified["costs"])
        self.assertIn("io_mib", uncertified["unverified_pareto"])
        policy = dict(objective="wall_s", pareto=["io_mib"])
        self.assertEqual(frontier([old], policy), ["old"])
        for version in ({}, None, [], {"io_mib": True}, {"io_mib": 1}, {"io_mib": 2}, {"io_mib": 3.}, {"io_mib": "3"}):
            rows = [old, dict(old, cost_evidence=version), fresh, uncertified]
            for order in (rows, rows[::-1]):
                self.assertEqual(frontier(order, policy), ["fresh"])
        for status in ("defer", "reject"):
            gate = dict(decision(w, io_mib=1) if status == "defer" else decision(w, wall_s=.1))
            self.assertEqual(gate["decision"], status)
            self.assertEqual(gate["cost_evidence"], {})
            self.assertEqual(frontier([old, gate], policy), [])
            self.assertEqual(frontier([old, gate], dict(policy, pareto=[])), ["old"])

    def test_runner_error_never_revives_an_old_cost(self):
        from tempfile import TemporaryDirectory
        import sys
        # Bind the real function before patching execution for the caller test.
        # Otherwise importing benchmark inside archive.trial captures the mock.
        import bioopt.benchmark
        here = Path(__file__).resolve().parents[1] / "skills/ao/scripts"
        with TemporaryDirectory() as d, patch.object(sys, "path", [str(here), *sys.path]):
            from bioopt.optimizer import archive
            root = Path(d)
            args = SimpleNamespace(task=root/"t", candidate=root/"c", policy=root/"p",
                                   campaign=root, workdir=root, hypothesis_id="h", change="chg")
            args.task.write_text("{}")
            args.candidate.write_text("{}")
            args.policy.write_text(json.dumps(dict(attempts=3, pareto=["io_mib"])))
            old = root/"attempt-00001"
            old.mkdir()
            archive.save(old/"decision.json", dict(candidate="old", decision="review", costs={"wall_s": 1, "io_mib": 1}))
            spec = SimpleNamespace(candidate_id="fresh", threads=1, manifest_sha256={})
            with patch("bioopt.contracts.load_spec", return_value=spec), \
                 patch("bioopt.execution.capture_environment", return_value={}), \
                 patch("bioopt.benchmark.run_benchmark", side_effect=RuntimeError("test error")):
                result = archive.trial(args)
            self.assertEqual(result["status"], "runner_error")
            self.assertEqual(result["cost_evidence"], {})
            self.assertEqual(result["frontier_for_review"], [])
            self.assertNotIn("cost_evidence", archive.read(old/"decision.json"))

    def test_no_process_endpoint(self):
        frames = samples()
        frames[-1]["processes"] = []
        w = window(frames)
        self.assertIn("partial_exited", w["flags"])
        self.assertNotIn("cpu_core_s", metrics(w))
        self.assertNotIn("tcp_mib", metrics(w))
        self.assertNotIn("io_mib", metrics(w))
        self.assertEqual(decision(w, cpu_core_s=99)["decision"], "defer")
        self.assertEqual(decision(w, cpu_core_s=0)["decision"], "reject")

    def test_unverified_cost_cannot_reject(self):
        from bioopt.optimizer.evaluate import observed_bounds
        for w, key, axis in [
                (window(samples(step=1048576)), "tcp_mib", "network"),
                (window(samples(step=1048576)), "io_mib", "io"),
                (window(samples()), "cpu_core_s", "cpu"),
                (window(samples()), "pss_mib", "memory"),
                (window(boards()), "vram_mib", "vram"),
                (window(boards()), "gpu_board_busy_s", "gpu")]:
            value = metrics(w)[key]
            self.assertEqual(decision(w, **{key: 0})["decision"], "reject")
            w["counter_evidence"].pop(axis)
            legacy_value = metrics(w)[key]
            for cap in [value*2, value, 0]:
                result = decision(w, **{key: cap})
                self.assertEqual(result["decision"], "defer")
                self.assertEqual(result["pairs"][0]["candidate"][key], legacy_value)
                self.assertNotIn(key, result["pairs"][0].get("candidate_observed_lower_bounds", {}))
            w["flags"].append("partial_" + axis)
            self.assertNotIn(key, observed_bounds(w))
            self.assertEqual(decision(w, **{key: 0})["decision"], "defer")

    def test_mixed_certification(self):
        old = window(samples(step=1048576))
        fresh = window(samples(step=1048576))
        old.pop("counter_evidence")
        for pair in ([old, fresh], [fresh, old]):
            self.assertEqual(decision(pair, tcp_mib=0)["decision"], "reject")
            self.assertEqual(decision(pair, tcp_mib=100)["decision"], "defer")
        cert = window(samples(step=1048576))
        cert["counter_evidence"].pop("network")
        self.assertEqual(decision(cert, tcp_mib=0, io_mib=0)["decision"], "reject")
        self.assertEqual(decision(cert, tcp_mib=0, io_mib=100)["decision"], "defer")

    def test_clock_and_exact_limits(self):
        data = samples(step=2**20)
        for drift in (-.001, 0., .001, .005, -.01):
            w = Window()
            for i, frame in enumerate(data):
                w.add(i*(.125+drift), (i+1)*(.125+drift), frame)
            summary = w.result()
            for metric, limit in (("io_mib", 12), ("tcp_mib", 12), ("cpu_core_s", 24/m.TICKS)):
                if abs(drift) <= .001:
                    self.assertEqual(metrics(summary)[metric], limit)
                    self.assertEqual(decision(summary, **{metric: limit})["decision"], "review")
                    self.assertEqual(decision(summary, **{metric: limit-1e-9})["decision"], "reject")
                    self.assertEqual(decision(summary, **{metric: limit+1e-9})["decision"], "review")
                else:
                    self.assertNotIn("observed_monotonic", summary)
                    self.assertEqual(decision(summary, **{metric: 0})["decision"], "defer")
                    self.assertEqual(decision(summary, pss_mib=0)["decision"], "reject")
                    self.assertEqual(decision(summary)["decision"], "review")
        self.assertEqual(decision(window(data), cpu_core_s=1)["cost_evidence"]["cpu_core_s"], 3)
        self.assertEqual(decision(window(data))["cost_evidence"]["pss_mib"], 1)

    def test_unknown_clocks_and_units(self):
        import copy
        frames = samples(step=2097152)
        for interval in (0, -1, None, True, float("nan"), float("inf"), "0.125", .4):
            f = copy.deepcopy(frames)
            f[5]["interval_seconds"] = interval
            w = window(f)
            self.assertNotIn("observed_monotonic", w)
            self.assertEqual(decision(w, io_mib=0)["decision"], "defer")
        for duration in (None, 0, -1, float("nan")):
            w = window(frames)
            w["duration_s"] = duration
            self.assertEqual(decision(w, io_mib=0)["decision"], "defer")
        for field, value in (("method", "UTC"), ("unit", "bytes"), ("covered_s", 0),
                             ("window_s", 1e7), ("value", True), ("value", "14"),
                             ("covered_s", float("nan")), ("method", True)):
            w = window(frames)
            w["observed_monotonic"]["tcp_mib"][field] = value
            self.assertEqual(decision(w, tcp_mib=0)["decision"], "defer")
            self.assertEqual(decision(w, io_mib=0)["decision"], "reject")
        for row in frames:
            row["io"].pop("tracked_io_delta_bytes")
        w = window(frames)
        self.assertEqual(w["observed_monotonic"]["io_mib"]["method"], "rate_interval")
        self.assertEqual(decision(w, io_mib=24)["decision"], "defer")
        frames[5]["io"]["tracked_io_delta_bytes"] = 2**21
        self.assertEqual(decision(window(frames), io_mib=0)["decision"], "defer")

    def test_counter_rebound_not_counted_twice(self):
        hi = {}
        last = {}
        values = []
        for v in (10, 20, 0, 22, 40, 2, 7, 41):
            cur = {17: (v, 0)}
            values.append(m.byte_delta(cur, last, hi)[0])
            last = cur
        self.assertEqual(values, [None, 10, 0, 2, 18, 0, 0, 1])
        self.assertEqual(sum(values[1:]), 31)

    def test_duplicate_context_is_never_charged_twice(self):
        sampler = monitor()
        dev = "0,A,x,20,1,1200,2000,15\n1,B,x,5,5,700,2000,5"
        procs = {i: SimpleNamespace(name="p", task=SimpleNamespace(started=i)) for i in (1, 2)}
        for order in ((400, 15), (15, 400)):
            frames = []
            text = f"A,1,{order[0]}\nA,2,28\nA,1,{order[1]}\nB,1,52"
            for i in range(6):
                with patch.object(m, "command", side_effect=[dev, text]):
                    raw = m.gpu_counters("mock")
                cards = sampler.gpu_rows(raw, procs, 50+i/8)
                self.assertEqual([g["tracked_vram_mib"] for g in cards], [28, 52])
                frames.append(dict(gpus=cards, target_interval_seconds=.125, interval_seconds=.125,
                                   counter_evidence={"gpu": 1, "vram": 1}))
            w = window(frames)
            self.assertEqual(decision(w, vram_mib=52)["decision"], "defer")
            self.assertEqual(decision(w, vram_mib=51)["decision"], "reject")
            self.assertEqual(decision(w, gpu_board_busy_s=0)["decision"], "defer")

    def test_legacy_partial_readings_are_not_bounds(self):
        for cause, axis, field, metric in [("one", "io", "tracked_io_delta_bytes", "io_mib"),
                                           ("missing", "network", "tracked_tcp_delta_bytes", "tcp_mib")]:
            frames = samples(cause, step=2**20)
            self.assertEqual(decision(window(frames), **{metric: 1})["decision"], "reject")
            for f in frames:
                f[axis].pop(field)
            self.assertEqual(decision(window(frames), **{metric: 1})["decision"], "defer")
        rows = boards("duplicate")
        self.assertEqual(decision(window(rows), vram_mib=1)["decision"], "reject")
        for g in rows[3]["gpus"]:
            g.pop("conflict_excluded", None)
        w = window(rows)
        self.assertNotIn("vram_conflict_excluded", w)
        self.assertEqual(decision(w, vram_mib=1)["decision"], "defer")
        for fake in (1, "true", [True]):
            w["vram_conflict_excluded"] = fake
            self.assertEqual(decision(w, vram_mib=1)["decision"], "defer")

    def test_no_duplicate_contributions(self):
        hi = {}
        keys = [(11, 70, 11, 70), (11, 70, 47, 76), (19, 71, 19, 71)]
        last = dict.fromkeys(keys, (7, 29))
        current = {k: (7+i, 29+2*i) for i, k in enumerate(keys, 1)}
        self.assertEqual(m.byte_delta(current, last, hi), (18, False))
        self.assertEqual(m.byte_delta(current, current, hi), (0, False))
        links = [Path(f"socket:[{i}]") for i in [41, 42, 42, 41]]
        with patch.object(Path, "iterdir", return_value=[1, 2]), \
             patch.object(m, "link_target", side_effect=links):
            self.assertEqual(m.task_socket_inodes([11, 19]), ({"41", "42"}, 2))
        def tcp(amount):
            return f"uid:42 ino:41 sk:7\n bytes_received:{amount} bytes_acked:4"
        other = "uid:42 ino:42 sk:8\n bytes_received:43 bytes_acked:9"
        with patch.object(m, "command", return_value=tcp(18)+"\n"+other):
            old = m.tcp_counters("mock", 42)
        with patch.object(m, "command", return_value=tcp(20)+"\n"+other.replace(":43", ":55")):
            new = m.tcp_counters("mock", 42)
        self.assertEqual(m.byte_delta(new, old, {})[0], 14)
        for first, second in ((20, 1000), (1000, 20)):
            with patch.object(m, "command", return_value=tcp(first)+"\n"+tcp(second)+"\n"+other):
                repeated = m.tcp_counters("mock", 42)
            self.assertEqual(list(repeated.values())[0][:2], (None, None))
            self.assertEqual(m.byte_delta(repeated, old, {})[0], 0)

    def test_tick_watermark_and_recovery(self):
        for case, ticks in (("rebound", 24), ("twice", 24), ("gap_reset", 24), ("new_pid", 23)):
            with self.subTest(case=case):
                data = samples(case, tick_step=50)
                total = ticks*50/m.TICKS
                w = window(data)
                self.assertIn("partial_cpu", w["flags"])
                self.assertEqual(w["observed_monotonic"]["cpu_core_s"]["value"], total)
                self.assertEqual(decision(w, cpu_core_s=total)["decision"], "defer")
                self.assertEqual(decision(w, cpu_core_s=total-1e-6)["decision"], "reject")
                self.assertEqual(decision(w, cpu_core_s=total+1)["decision"], "defer")
                self.assertEqual(decision(w, io_mib=0)["decision"], "defer" if case in ("gap_reset", "new_pid") else "review")
                stable = window(samples(case, count=25, tick_step=50)[12:])
                self.assertEqual(decision(stable, cpu_core_s=1200/m.TICKS)["decision"], "review")

    def test_previous_cpu_watermark_unknown(self):
        data = samples("rebound", tick_step=50)
        for pos in (0, 7, 11):
            frame = data[pos]["counter_evidence"]
            for fake in (None, True, 1., "1", 2):
                frame["cpu_high_water"] = fake
                w = window(data)
                self.assertEqual(decision(w, cpu_core_s=0)["decision"], "defer")
                self.assertEqual(decision(w, io_mib=0)["decision"], "review")
            frame["cpu_high_water"] = 1
        w = window(data)
        w["counter_evidence"].pop("cpu_high_water")
        w["observed_monotonic"]["cpu_core_s"]["value"] = 20.5
        self.assertEqual(decision(w, cpu_core_s=15)["decision"], "defer")
        self.assertEqual(decision(w)["decision"], "review")

    def test_full_interval_charge(self):
        import math
        cases = (("cpu","tracked_cpu_delta_ticks","cpu_core_s","tracked_core_equivalents"),
                 ("io","tracked_io_delta_bytes","io_mib","tracked_observed_write_Bps"),
                 ("network","tracked_tcp_delta_bytes","tcp_mib","tracked_tcp_rx_Bps_estimate"))
        for axis, field, name, direction in cases:
            data = samples(step=2**20, tick_step=50)
            limit = window(data)["observed_monotonic"][name]["value"]
            for fake in (None, float("nan"), float("inf"), True, -1, "3"):
                data[5][axis][field] = fake
                w = window(data)
                self.assertEqual(decision(w, **{name: limit*.95})["decision"], "defer")
                self.assertEqual(decision(w, **{name: 0})["decision"], "defer")
                self.assertEqual(decision(w)["decision"], "review")
            for frame in data:
                frame[axis].pop(field)
            for remove in (False, True):
                if remove:
                    data[5][axis].pop(direction)
                w = window(data)
                self.assertEqual(decision(w, **{name: limit*.95})["decision"], "defer")
                self.assertEqual(decision(w, **{name: 0})["decision"], "defer")
                self.assertNotIn(name, decision(w)["cost_evidence"])
                self.assertNotIn(name, decision(w, pareto=[name])["costs"])
            w = window(samples(step=2**20, tick_step=50))
            row = w["observed_monotonic"][name]
            for seconds in (1.375, 1.5+1e-6):
                row["covered_s"] = seconds
                self.assertEqual(decision(w, **{name: limit})["decision"], "defer")
            for direction in (0., 2.):
                row["covered_s"] = math.nextafter(1.5, direction)
                self.assertEqual(decision(w, **{name: limit})["decision"], "review")
                self.assertEqual(decision(w, **{name: limit-1e-6})["decision"], "reject")

    def test_byte_watermark_survives_absence(self):
        for identity in ((1, 50, 7, 80), ("31", "sk")):
            for gaps in ((5,), (4, 5), (2, 3, 5, 8, 9)):
                old, high, total = {}, {}, 0
                for i in range(13):
                    now = {0: (2*i, i)}
                    if i not in gaps:
                        now[identity] = (0, 1) if i-1 in gaps else (2*i, i)
                    amount, _ = m.byte_delta(now, old, high)
                    total += amount or 0
                    old = now
                self.assertLessEqual(total, 72)
                self.assertGreaterEqual(total, 36)
                self.assertEqual(m.byte_delta({99: (1000, 1000)}, old, high)[0], None)

    def test_bounded_watermarks(self):
        high = {}
        with patch.object(m, "WATERMARK_LIMIT", 2):
            for i in range(500):
                value, unknown = m.byte_delta({i: (20, 10)}, {i: (4, 2)}, high)
                self.assertEqual((value, unknown), (24, False) if i < 2 else (None, True))
                self.assertLessEqual(len(high), 2)
            self.assertEqual(m.byte_delta({1:(21, 10)}, {1:(20, 10)}, high), (1, False))
            w = window(samples("restart", step=2**20))
            self.assertNotIn("cpu_core_s", metrics(w))
            self.assertEqual(decision(w, cpu_core_s=0)["decision"], "reject")
            self.assertEqual(decision(w, cpu_core_s=30)["decision"], "defer")
            self.assertEqual(decision(w, io_mib=30)["decision"], "defer")

    def test_previous_partial_bytes_are_diagnostic(self):
        for case, metric in (("one", "io_mib"), ("close", "tcp_mib")):
            clean = window(samples(step=2**20))
            clean["counter_evidence"].pop("byte_high_water")
            self.assertEqual(decision(clean, **{metric: 12})["decision"], "review")
            w = window(samples(case, step=2**20))
            self.assertEqual(decision(w, **{metric: 11})["decision"], "reject")
            for invalid in (None, False, True, "1", 1., 2):
                w["counter_evidence"]["byte_high_water"] = invalid
                self.assertEqual(decision(w, **{metric: 11})["decision"], "defer")
                self.assertEqual(decision(w)["decision"], "review")

"""Synthetic Watch inputs, no GPU, driver or root privileges required."""
from argparse import Namespace
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from bioopt import monitor
from bioopt.watch import stage
from bioopt.watch_metrics import disk_extra, limits, tcp_details
from bioopt.watch_report import summarize, compare, read_stages


def frame(t):
    return {"time_utc": datetime.fromtimestamp(t, timezone.utc).isoformat(),
            "host": "test", "uid": 22, "scope": {"type": "project"},
            "target_interval_seconds": .5,
            "cpu": {"tracked_core_equivalents": 2, "blocked_threads": 1},
            "memory": {"tracked_observed_pss_bytes": 120},
            "io": {"tracked_logical_read_Bps": 100, "tracked_observed_read_Bps": 0},
            "network": {"tracked_tcp_connections": int(t >= 1)},
            "gpus": [{"uuid": "gpu", "tracked_vram_mib": 100, "total_mib": 800,
                      "other_compute_processes": 1, "gpu_pct": 80, "process_sample_monotonic": 10,
                      "processes": [{"sm_pct": None}, {"sm_pct": 37}]}]}


class WatchTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "test.jsonl"

    def report(self, rows, stages=()):
        self.path.write_text("".join(json.dumps(r) + "\n" for r in rows))
        return summarize(self.path, stages)

    def test_clipped_windows_do_not_leak_snapshot_gauges(self):
        result = self.report([frame(0), frame(.5), frame(1), frame(1.5)],
                             [dict(name="x", start=.25, end=.75), dict(name="y", start=.6, end=.74)])
        total = result["total"]
        self.assertEqual(total["axes"]["cpu"]["tracked_core_equivalents"]["integral"], 3)
        self.assertEqual(total["axes"]["io"]["tracked_logical_read_Bps"]["integral"], 150)
        self.assertIn("logical_reads_without_storage_reads", total["flags"])
        self.assertIn("shared_device", total["flags"])
        gpu = total["axes"]["gpu"]["gpu"]
        self.assertEqual(gpu["max_pid_sm_pct"]["peak"], 37)
        self.assertEqual(gpu["distinct_pmon_polls"], 1)
        x, y = result["stages"]
        self.assertEqual(x["axes"]["network"]["tracked_tcp_connections"]["peak"], 0)
        self.assertEqual(x["axes"]["cpu"]["tracked_core_equivalents"]["integral"], 1)
        self.assertEqual(y["snapshots"], 0)
        self.assertIn("short_window", y["flags"])
        self.assertFalse(y["axes"]["gpu"])

    def test_missing_stale_and_legacy(self):
        row = frame(.5)
        row["gpus"][0]["process_sample_age_seconds"] = .4
        row["gpus"][0].pop("other_compute_processes")
        row.pop("network")
        x = self.report([frame(0), row, frame(4)], [dict(name="z", start=.2, end=.7)])
        self.assertEqual(x["total"]["dropped_gaps"], 1)
        self.assertIn("incomplete_window", x["total"]["flags"])
        self.assertIsNone(x["total"]["axes"]["network"]["tracked_tcp_connections"]["mean"])
        self.assertIsNone(x["stages"][0]["axes"]["gpu"]["gpu"]["max_pid_sm_pct"]["mean"])
        self.assertFalse(compare(x["total"], x["total"])["auto_accept"])

    def test_reset_and_empty(self):
        self.assertIsNone(monitor.delta(1, 9, 1))
        for frames in [[], [frame(1), frame(1)], [frame(1), dict(frame(2), uid=40)]]:
            with self.assertRaises(ValueError):
                self.report(frames)

    def test_cgroup_nested_caps(self):
        root = self.root
        (root/"4").mkdir()
        (root/"4/cgroup").write_text("0::/parent/task\n")
        (root/"parent/task").mkdir(parents=True)
        (root/"parent/cpu.max").write_text("200000 100000")
        (root/"parent/task/cpu.max").write_text("800000 100000")
        (root/"parent/memory.max").write_text("1000")
        (root/"parent/memory.current").write_text("852")
        with patch.object(os, "sched_getaffinity", return_value=set(range(6))):
            info = limits(4, root, root)
        self.assertEqual(info["cpu_capacity_cores"], 2)
        self.assertEqual(info["memory_group_current_bytes"], 852)

    def test_device_queue(self):
        data = disk_extra((0, 0, 0, 5, 14, 600), (0, 0, 0, 3, 4, 100), .5)
        self.assertEqual(data, dict(await_ms=5, iops=4, queue_depth=1))
        self.assertIsNone(disk_extra((0,)*6, None, .5)["await_ms"])

    def test_packets(self):
        self.assertEqual(tcp_details("rtt:0.26/1.2 retrans:0/8"), (.26, 8))
        self.assertEqual(tcp_details(""), (None, None))
        self.assertEqual(monitor.tcp_rates({}, {}, 1), (0, 0))
        self.assertEqual(monitor.tcp_rates({1:(20,30)}, {}, 1), (None,None))
        self.assertEqual(monitor.tcp_rates({1:(20,30)}, {1:(10,20)}, .5), (20,20))

    def test_marker(self):
        with self.assertRaisesRegex(ValueError, "test"):
            with stage("compute", path=self.path):
                raise ValueError("test")
        self.assertFalse(read_stages(self.path)[0]["complete"])

    def test_pid_isolation(self):
        args = Namespace(interface="test")
        selector = monitor.ProjectScope(None, {(22, 30)})
        class Pool:
            def submit(self, *args):
                return None
        mon = monitor.Monitor(args, 0, Pool(), selector)
        proc = monitor.Process(monitor.Task("p",1,"R",42,30,1,0,2,0,0),10,"p")
        cards = {"dev": dict(uuid="dev",index=3,processes=[])}
        result = mon.gpu_rows((cards, [("dev",22,100),("dev",23,200)]), {22:proc}, 10)
        self.assertEqual(result[0]["tracked_vram_mib"],100)
        self.assertEqual(result[0]["other_compute_processes"],1)
        self.assertEqual(len(result[0]["processes"]),1)

    def test_unavailable_marker_does_not_mask_workload(self):
        with patch("bioopt.watch._allocator_stats", side_effect=RuntimeError("CUDA unavailable")):
            with stage("no-cuda", cuda=True, path=self.path):
                pass
            self.assertEqual(read_stages(self.path)[0]["cuda_after"], {"unavailable": "RuntimeError"})
        with self.assertRaisesRegex(RuntimeError, "worker error"):
            with stage("missing-file", path=self.root/"absent"/"stage.jsonl"):
                raise RuntimeError("worker error")

    def test_device_changes_and_missing_tcp(self):
        old = self.report([frame(0), frame(.5)])["total"]
        row = frame(.5)
        row.pop("network")
        row["gpus"][0]["uuid"] = "alternate"
        new = self.report([frame(0), row])["total"]
        change = compare(old, new)
        self.assertIn("tcp_visibility_unknown", change["flags"])
        self.assertIn("different_device_sets", change["flags"])
        self.assertIsNone(change["delta"]["vram.gpu.mib_seconds"]["candidate"])
        self.assertEqual(change["delta"]["memory.pss_byte_seconds"]["baseline"], 60)
        self.assertIsNone(change["delta"]["gpu.alternate.gpu_pct"]["change_pct"])

    def test_summary_recovers_from_malformed_marker(self):
        from bioopt.watch_report import write_summary
        self.report([frame(0), frame(.5)])
        stages = self.root / "markers.jsonl"
        stages.write_text('{"unfinished":')
        receipt = {"log": str(self.path)}
        write_summary(receipt, stages)
        self.assertIn("summary_error", receipt)
        self.assertEqual(json.loads(Path(receipt["summary"]).read_text())["frames"], 2)

    def test_pair_requires_unique_completed_stages(self):
        from bioopt.watch_report import save_pair
        frames = [frame(0), frame(.5), frame(1)]
        spec = dict(name="load", start=0, end=1)
        pair = {"runs": {}}
        for label in ("baseline", "candidate"):
            stages = [spec, dict(spec, name="batch"), dict(spec, name="check", complete=label=="baseline")]
            if label == "candidate":
                stages.append(dict(spec, name="batch"))
            path = self.root / (label + ".json")
            path.write_text(json.dumps(self.report(frames, stages)))
            pair["runs"][label] = {"resources": {"summary": str(path)}}
        save_pair(pair, self.root)
        result = json.loads(Path(pair["resource_comparison"]).read_text())
        self.assertEqual(list(result["stages"]), ["load"])
        self.assertEqual(result["unpaired_stages"], ["batch", "check"])
        self.assertFalse(result["auto_accept"])

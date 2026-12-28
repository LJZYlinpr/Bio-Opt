"""Linux companion tests for explicit observer scope and separate lifetime counters."""
from argparse import Namespace
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from bioopt import execution, monitor, watch_report


class ObserverOptions(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)

    def test_options(self):
        self.assertEqual(execution._watch_options({}), ("auto", .5))
        for x in ("0", "-1", "nan", "inf", "", "1e300", "0.0001"):
            with self.assertRaises(ValueError):
                execution._watch_options({"BIOOPT_WATCH_INTERVAL_SECONDS": x})
        env = {"BIOOPT_WATCH_DEVICE_MODE": "cpu"}
        with self.assertRaises(ValueError):
            execution._watch_options(env)
        with self.assertRaises(ValueError):
            execution._watch_options(dict(env, CUDA_VISIBLE_DEVICES="0"))
        self.assertEqual(execution._watch_options(dict(env, CUDA_VISIBLE_DEVICES="")), ("cpu", .5))

    def test_disabled_and_child_environment(self):
        env = dict(os.environ, BIOOPT_WATCH_DEVICE_MODE="cpu", CUDA_VISIBLE_DEVICES="")
        code = 'import os;print(repr(os.environ["CUDA_VISIBLE_DEVICES"]))'
        for enabled in (False, True):
            path = self.path / f"test{enabled}.log"
            argv = [sys.executable, "-S", "-c", code]
            run = execution.run_command(argv, path, self.path, env, 10, monitor=enabled)
            self.assertEqual(run["status"], 0)
            self.assertEqual(path.read_text().strip(), "''")
            self.assertEqual(enabled, "resources" in run)
            self.assertEqual(run["peak_rss_kib"], run["wait4_usage"]["maxrss_kib"])
            if enabled:
                self.assertEqual(run["resources"]["pid"], run["wait4_usage"]["pid"])
                self.assertFalse(run["resources"]["gpu_poll_requested"])

    def test_explicit_frame_states(self):
        args = Namespace(user="test", until_exit=True, interval=.5, interface=None)
        selector = monitor.ProjectScope(None, {(42, 12)})
        cases = (("42", "tool", None, "skipped_cpu"), ("", None, None, "tool_unavailable"),
                 ("", "tool", None, "query_failed"), ("", "tool", ({}, []), "no_visible_boards"),
                 ("43", "tool", ({"board": {"processes": []}}, []), "no_tracked_devices"))
        with ThreadPoolExecutor(max_workers=2) as pool:
            for token, tool, gpu, expected in cases:
                with patch.dict(os.environ, {"_BIOOPT_WATCH_SKIP_GPU_PID": token}):
                    sampler = monitor.Monitor(args, os.getuid(), pool, selector)
                sampler.smi = tool
                sampler.ss = None
                with patch.object(monitor, "user_tasks", return_value=({}, {})), \
                        patch.object(monitor, "gpu_counters", return_value=gpu) as query:
                    frame = sampler.sample()
                    self.assertEqual(frame["gpu_query"], expected)
                    self.assertEqual(query.call_count, int(token != "42"))

    def test_gaps_endpoints_and_legacy(self):
        path = self.path / "events.jsonl"
        stamps = (.2, .7, 2.4, 2.9)
        rows = [dict(time_utc=datetime.fromtimestamp(t, timezone.utc).isoformat(),
                     target_interval_seconds=.5, gpus=None, gpu_query="skipped_cpu",
                     cpu={"tracked_core_equivalents": 0}) for t in stamps]
        rows[-1]["processes"] = []
        path.write_text("".join(json.dumps(r) + "\n" for r in rows))
        b = dict(start=0., end=3., elapsed_seconds=3.)
        report = watch_report.summarize(path, execution_bounds=b)
        w = report["execution_window"]
        self.assertEqual(w["dropped_gaps"], 1)
        self.assertAlmostEqual(w["unsampled_head_s"], .2)
        self.assertAlmostEqual(w["unsampled_tail_s"], .1)
        self.assertIn("partial_exited", w["flags"])
        self.assertEqual(w["axes"]["cpu"]["tracked_core_equivalents"]["integral"], 0.)
        self.assertIsNone(w["axes"]["io"]["tracked_observed_read_Bps"]["integral"])
        for r in rows:
            del r["gpu_query"]
        path.write_text("".join(json.dumps(r) + "\n" for r in rows))
        legacy = watch_report.summarize(path)
        self.assertNotIn("execution_window", legacy)
        self.assertNotIn("gpu_query_frames", legacy)
        self.assertEqual(legacy["total"], report["total"])

    def test_shared_first_frame_and_gpu_skip_status(self):
        path = self.path / "gpu.jsonl"
        frames = [dict(time_utc=datetime.fromtimestamp(t, timezone.utc).isoformat(),
                       target_interval_seconds=.5, gpus=None, gpu_query="query_failed")
                  for t in (0., .5, 1.)]
        frames[0].update(gpu_query="queried", gpus=[{"uuid": "board", "other_compute_processes": 1}])
        frames[-1].update(gpu_query="no_tracked_devices", gpus=[])
        path.write_text("".join(json.dumps(r) + "\n" for r in frames))
        report = {"log": str(path)}
        watch_report.write_summary(report, self.path / "missing-stages")
        self.assertEqual(report["device_sharing"], "observed_shared")
        self.assertEqual(report["gpu_query_frames"], {"queried": 1, "query_failed": 1, "no_tracked_devices": 1})
        self.assertIn("gpu_query_missing", report["flags"])

    def test_clock_discontinuity_preserves_total(self):
        path = self.path / "clock.jsonl"
        frames = [dict(time_utc=datetime.fromtimestamp(t, timezone.utc).isoformat(),
                       target_interval_seconds=.5, gpus=[]) for t in (0., .5)]
        path.write_text("".join(json.dumps(r) + "\n" for r in frames))
        result = watch_report.summarize(path, execution_bounds={"start": 1., "end": 0., "elapsed_seconds": .2})
        self.assertNotIn("execution_window", result)
        self.assertAlmostEqual(result["total"]["covered_s"], .5)

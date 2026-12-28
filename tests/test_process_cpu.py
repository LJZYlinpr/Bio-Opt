"""Test only against the private prototype and self-launched children."""
import json, os, subprocess, signal, sys, tempfile, resource, threading, time, unittest
from pathlib import Path
from unittest.mock import patch
from bioopt import execution as ex, probe

class Controls(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.h = Path(tmp.name)
        self.i = 0
        self.work = self.h / 'load.py'
        self.work.write_text('print(sum(i*i%65521 for i in range(3000000)))')
        self.env = dict(os.environ, BIOOPT_WATCH_DEVICE_MODE='process-cpu', CUDA_VISIBLE_DEVICES='')
        self.env.pop("BIOOPT_WATCH_INTERVAL_SECONDS", None)

    def start(self, code=None, *, env=None, timeout=5, monitor=True, argv=None):
        self.i += 1
        log = self.h / (str(self.i) + '.log')
        args = argv or [sys.executable, '-B', '-c', code or "print('ok')"]
        r = ex.run_command(args, log, self.h, env or self.env, timeout, monitor=monitor)
        return r

    def numeric(self, **kwargs):
        return self.start(argv=[sys.executable, '-B', str(self.work), '325'], **kwargs)

    def frames(self, r):
        q = r['resources']
        rows = [json.loads(z) for z in Path(q['file']).read_text().splitlines()]
        self.assertEqual(rows[-1], dict(event='wait4_return', at=r['elapsed_seconds'], processes=[]))
        for f in rows[:-1]:
            for row in f['processes']:
                self.assertTrue(0 <= row['begin'] <= row['end'] <= r['elapsed_seconds'])
        return rows[:-1]

    def test_scope_and_cuda_and_no_monitor(self):
        e = self.env.copy()
        e.pop('CUDA_VISIBLE_DEVICES')
        for d in (e, dict(e, CUDA_VISIBLE_DEVICES='0'), dict(self.env, BIOOPT_WATCH_INTERVAL_SECONDS='nan'), dict(self.env, BIOOPT_WATCH_INTERVAL_SECONDS='0')):
            with self.assertRaises(ValueError):
                self.start(env=d)
            self.assertNotIn('resources', self.start(env=d, monitor=False))
        r = self.start("import os;assert os.environ['BIOOPT_WATCH_DEVICE_MODE']=='process-cpu' and os.environ['CUDA_VISIBLE_DEVICES']==''")
        self.assertEqual(r['status'], 0)
        self.assertEqual(r['resources']['period'], 0.04)
        self.assertEqual(r['resources']['device_mode'], 'process-cpu')

    def test_original_option(self):
        self.assertEqual(ex._watch_options({}), ('auto', 0.5))
        self.assertEqual(ex._watch_options(dict(self.env, BIOOPT_WATCH_DEVICE_MODE='cpu')), ('cpu', 0.5))

    def test_missed_instant(self):
        r = self.start(argv=['/bin/true'])
        self.assertEqual(r['status'], 0)
        if 'root' in r['resources']:
            s = r['resources']['root']['cpu_ticks']
            if s['pairs'] == 0:
                self.assertIsNone(s['observed_delta'])
        q = probe.report([], 0.03, 0.04)
        self.assertEqual(q['pss']['covered_s'], 0)
        self.assertIsNone(q['pss']['sampled_peak_bytes'])

    def test_worker_thread_child_and_grandchild(self):
        nested = "import subprocess,sys;sys.exit(subprocess.call([sys.executable,'-B'," + repr(str(self.work)) + ",'12']))"
        code = "import threading,subprocess,sys; t=threading.Thread(target=lambda:subprocess.check_call([sys.executable,'-B','-c'," + repr(nested) + ']));t.start();t.join()'
        r = self.start(code)
        root = r['wait4_usage']['pid']
        frames = self.frames(r)
        self.assertEqual(r['status'], 0)
        self.assertTrue(any((len(f['processes']) == 3 for f in frames)))
        for f in frames:
            seen = set()
            for item in f['processes']:
                if not seen:
                    self.assertEqual(item['pid'], root)
                else:
                    self.assertIn(item['ppid'], seen)
                seen.add(item['pid'])
        self.assertIn('no aggregation', r['resources']['scope'])

    def test_timeout_and_signal(self):
        r = self.start('while True: pass', timeout=0.12)
        self.assertEqual(r['status'], 'timeout')
        self.frames(r)
        r = self.start('import os,signal;os.kill(os.getpid(),signal.SIGTERM)')
        self.assertEqual(r['status'], -signal.SIGTERM)
        self.assertEqual(self.start()['status'], 0)

    def test_error_and_spawn(self):
        self.assertEqual(self.start("raise RuntimeError('intentional')")['status'], 1)
        self.assertEqual(self.start(argv=[str(self.h / 'does-not-exist')])['status'], 'spawn_failed')
        self.assertEqual(self.start()['status'], 0)

    def test_wrong_pid_and_birth_and_after_reap(self):
        with subprocess.Popen([sys.executable, '-c', 'import sys;sys.stdin.buffer.read(1)'], stdin=subprocess.PIPE) as child:
            ident = probe.Identity(child.pid, os.getpid())
            try:
                with self.assertRaises(ProcessLookupError):
                    probe.Identity(child.pid, os.getpid() + 1)
                ident.birth += 1
                with self.assertRaises(ProcessLookupError):
                    ident.verify()
                ident.birth -= 1
                ident.verify()
                child.communicate(input=b'x')
                with self.assertRaises(OSError):
                    ident.verify()
            finally:
                ident.close()
        with self.assertRaises(OSError):
            probe.Identity(2 ** 30, os.getpid())

    def test_denied_pss_and_io(self):
        read = probe.read

        def deny(fd, name):
            if name in ('smaps_rollup', 'io'):
                raise PermissionError()
            return read(fd, name)
        with patch.object(probe, 'read', deny):
            r = self.numeric()
        q = r['resources']
        self.assertEqual(r['status'], 0)
        self.assertIsNone(q['root']['pss']['sampled_peak_bytes'])
        self.assertIsNone(q['root']['read_bytes']['observed_delta'])
        self.assertGreater(q['root']['cpu_ticks']['pairs'], 1)
        self.assertIn('smaps_rollup:PermissionError', q['issues'])

    def test_missing_optional_module(self):
        with patch.dict(sys.modules, {'bioopt.probe': None}):
            r = self.start()
            self.assertEqual(r['status'], 0)
            self.assertEqual(r['resources']['status'], 'diagnostic_unavailable')
            self.assertIn(r['resources']['error'], ('ImportError', 'ModuleNotFoundError'))

    def test_gaps_and_reset(self):
        rows = []
        for (t, c, k) in [(0, 1, 1), (0.04, 5, 1), (0.2, 10, 1), (0.23, 2, 1), (0.26, 9, 2)]:
            rows.append([dict(pid=1, start_tick=k, begin=t, end=t + 0.001, cpu_ticks=c, rss=2, pss=1, read_bytes=0, write_bytes=0, rchar=0, wchar=0)])
        m = probe.report(rows, 0.3, 0.04)
        self.assertEqual(m['cpu_ticks']['pairs'], 1)
        self.assertAlmostEqual(m['cpu_ticks']['covered_s'], 0.039)
        self.assertEqual(m['cpu_ticks']['observed_delta'], 4)
        self.assertEqual(m['read_bytes']['observed_delta'], 0)
        self.assertEqual(m['pss']['pairs'], 2)

    def test_resource_error_and_worker_exception(self):
        with patch.object(probe, 'Identity', side_effect=OSError(24, 'too many open files')):
            r = self.start()
            self.assertEqual(r['status'], 0)
            self.assertEqual(r['resources']['status'], 'diagnostic_unavailable')
        with patch.object(probe.Probe, 'walk', side_effect=RuntimeError('forced')):
            r = self.start()
            self.assertEqual(r['status'], 0)
            self.assertIn('worker:RuntimeError', r['resources']['issues'])
            self.assertIsNone(r['resources']['root']['read_bytes']['observed_delta'])
        self.assertEqual(self.start()['status'], 0)

    def test_exclusive_output(self):
        path = self.h / '1.process.jsonl'
        path.write_text('sentinel')
        r = self.start()
        self.assertEqual(r['status'], 0)
        self.assertEqual(path.read_text(), 'sentinel')
        self.assertEqual(r['resources']['status'], 'diagnostic_partial')

    def test_cleanup_low_limit(self):
        fds = lambda : len(os.listdir('/proc/self/fd'))
        old = resource.getrlimit(resource.RLIMIT_NOFILE)
        n = fds()
        threads = threading.active_count()
        try:
            resource.setrlimit(resource.RLIMIT_NOFILE, (min(old[0], n + 20), old[1]))
            for i in range(30):
                r = self.start(argv=['/bin/true'])
                self.assertEqual(r['status'], 0)
            self.assertEqual(fds(), n)
            self.assertEqual(threading.active_count(), threads)
        finally:
            resource.setrlimit(resource.RLIMIT_NOFILE, old)

    def test_observer_fault_and_interrupt_cleanup(self):
        thread_count = threading.active_count()
        with patch.object(ex.os, 'wait4', side_effect=KeyboardInterrupt()):
            with self.assertRaises(KeyboardInterrupt):
                self.start('while True:pass')
        self.assertEqual(threading.active_count(), thread_count)
        self.assertEqual(self.start()['status'], 0)

    def test_slow_observer_teardown(self):
        blocked = threading.Event()
        active = threading.active_count()

        def hang(*args):
            blocked.wait(1)
        with patch.object(probe.Probe, 'walk', hang):
            try:
                r = self.start()
                self.assertEqual(r['status'], 0)
                self.assertEqual(r['resources']['status'], 'diagnostic_abandoned')
            finally:
                blocked.set()
        for t in threading.enumerate():
            if t.name.endswith('(collect)'):
                t.join(2)
        self.assertEqual(threading.active_count(), active)

    def test_ao_remains_defer(self):
        from bioopt.optimizer.evaluate import evaluate
        roles = ['baseline', 'candidate']
        pairs = []
        diagnostic = self.numeric()
        for j in [0, 1]:
            runs = {}
            for (role, arm) in zip(roles, ['work', 'short']):
                runs[role] = dict(diagnostic, elapsed_seconds=2.0 if role == 'baseline' else 1.0)
            runs['validate'] = {'status': 0}
            pairs.append(dict(runs=runs, warmup=False, order=roles[::1 - 2 * j]))
        receipt = dict(status='pass', warmups=0, repeats=2, pairs=pairs)
        for key in ['wall_s', 'cpu_core_s', 'pss_mib', 'gpu_board_busy_s', 'vram_mib', 'io_mib', 'tcp_mib']:
            o = evaluate(receipt, dict(attempts=1, objective=key))
            self.assertEqual(o['decision'], 'defer', o)
            if key == 'wall_s':
                self.assertEqual(o['reason'], 'check_unobserved_contention')
            else:
                c = evaluate(receipt, dict(attempts=1, caps={key: 1000000000.0}))
                self.assertEqual(c['reason'], 'missing_cap_measurement:' + key)
if __name__ == '__main__':
    unittest.main(verbosity=2)

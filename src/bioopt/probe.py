"""Linux prototype. Diagnostic timeline, never emits legacy full-observer metrics."""
import math, os, threading, time, select, json
from pathlib import Path
from contextlib import ExitStack
from collections import Counter
clock = time.monotonic
HZ = os.sysconf('SC_CLK_TCK')
PAGE = os.sysconf('SC_PAGE_SIZE')
LIVE_CAP = 64

def read(fd, file):
    f = os.open(file, os.O_RDONLY | os.O_CLOEXEC, dir_fd=fd)
    with os.fdopen(f, 'rb') as stream:
        return stream.read(65536)

def stat(fd):
    s = read(fd, 'stat').rsplit(b') ', 1)[1].split()
    if s[0] in (b'Z', b'X', b'x'):
        raise ProcessLookupError()
    return (int(s[1]), int(s[19]), int(s[11]) + int(s[12]), int(s[21]) * PAGE)

def ready(pidfd):
    if pidfd is None:
        return False
    p = select.poll()
    p.register(pidfd, select.POLLIN)
    return bool(p.poll(0))

class Identity:

    def __init__(self, pid, ppid):
        with ExitStack() as fds:
            self.pid = pid
            self.pfd = None
            if hasattr(os, 'pidfd_open'):
                self.pfd = os.pidfd_open(pid)
                fds.callback(os.close, self.pfd)
            self.fd = os.open('/proc/' + str(pid), os.O_DIRECTORY | os.O_RDONLY | os.O_CLOEXEC)
            fds.callback(os.close, self.fd)
            (self.ppid, self.birth, *_) = stat(self.fd)
            if ppid != self.ppid or ready(self.pfd) or os.fstat(self.fd).st_uid != os.getuid():
                raise ProcessLookupError()
            self.stack = fds.pop_all()

    def close(self):
        self.stack.close()

    def verify(self):
        (p, b, c, r) = stat(self.fd)
        if (p, b) != (self.ppid, self.birth) or ready(self.pfd) or os.fstat(self.fd).st_uid != os.getuid():
            raise ProcessLookupError()
        return (c, r)

def counters(fd, filename, keys, scale, errors):
    try:
        v = {s.split(b':')[0].decode(): int(s.split()[1]) * scale
             for s in read(fd, filename).splitlines() if s.split(b':')[0].decode() in keys}
    except (OSError, ValueError, UnicodeError, IndexError) as e:
        errors[filename + ':' + type(e).__name__] += 1
        v = {}
    for k in keys:
        if k not in v:
            errors[filename + ':missing:' + k] += 1
    return [v.get(k) for k in keys]

class Probe:

    def __init__(self, pid, start, interval):
        if not math.isfinite(interval) or not 0.001 <= interval < threading.TIMEOUT_MAX:
            raise ValueError('period')
        self.origin = start
        self.period = interval
        self.errors = Counter()
        self.ticks = []
        self.stop = threading.Event()
        self.cpu = None
        self.worker = threading.Thread(target=self.collect, daemon=True)
        self.root = Identity(pid, os.getpid())

    def walk(self, ident, rows, seen, depth):
        if ident.pid in seen or len(seen) >= LIVE_CAP or depth > 8:
            self.errors['duplicate_or_limit'] += 1
            return
        seen.add(ident.pid)
        begin = clock()
        (ticks, stat_rss) = ident.verify()
        (rss, pss) = counters(ident.fd, 'smaps_rollup', ['Rss', 'Pss'], 1024, self.errors)
        (rb, wb, rc, wc) = counters(ident.fd, 'io', ['read_bytes', 'write_bytes', 'rchar', 'wchar'], 1, self.errors)
        ids = set()
        try:
            with os.scandir('/proc/self/fd/' + str(ident.fd) + '/task') as tasks:
                for (i, task) in enumerate(tasks):
                    if i >= LIVE_CAP:
                        self.errors['thread_limit'] += 1
                        break
                    if task.name.isdigit():
                        ids.update(map(int, read(ident.fd, 'task/' + task.name + '/children').split()))
        except (OSError, ValueError) as e:
            self.errors['children:' + type(e).__name__] += 1
        ident.verify()
        # Append only after the second identity check. Each row has its own read-time bounds.
        rows.append(dict(pid=ident.pid,
            ppid=ident.ppid,
            start_tick=ident.birth,
            begin=begin - self.origin,
            end=clock() - self.origin,
            cpu_ticks=ticks,
            rss=rss,
            stat_rss=stat_rss,
            pss=pss,
            read_bytes=rb,
            write_bytes=wb,
            rchar=rc,
            wchar=wc))
        for pid in sorted(ids):
            if len(seen) >= LIVE_CAP:
                self.errors['child_limit'] += 1
                break
            try:
                child = Identity(pid, ident.pid)
                try:
                    ident.verify()
                    self.walk(child, rows, seen, depth + 1)
                finally:
                    child.close()
            except OSError as e:
                self.errors['child:' + type(e).__name__] += 1

    def collect(self):
        tic = time.thread_time()
        try:
            due = clock()
            while not self.stop.is_set():
                rows = []
                try:
                    self.walk(self.root, rows, set(), 0)
                except ProcessLookupError:
                    break
                except OSError as e:
                    self.errors['root:' + type(e).__name__] += 1
                self.ticks.append(rows)
                if len(self.ticks) >= 4096:
                    self.errors['frame_limit'] += 1
                    break
                due += self.period
                now = clock()
                if due <= now:
                    missed = math.floor((now - due) / self.period) + 1
                    due += missed * self.period
                    self.errors['skipped'] += missed
                if self.stop.wait(max(0, due - clock())):
                    break
        except Exception as exc:
            self.errors['worker:' + type(exc).__name__] += 1
        finally:
            self.root.close()
            self.cpu = time.thread_time() - tic

def report(frames, duration, period):
    result = {}
    for k in ('cpu_ticks', 'rss', 'pss', 'read_bytes', 'write_bytes', 'rchar', 'wchar'):
        valid = []
        spans = []
        increments = []
        previous = None
        for rows in frames:
            x = rows[0] if rows else None
            if x is None or x[k] is None or (not 0 <= x['begin'] <= x['end'] <= duration):
                previous = None
                continue
            valid.append(x)
            # A reset, missing frame or long gap cannot supply a valid delta.
            if (previous is not None
                    and (x['pid'], x['start_tick']) == (previous['pid'], previous['start_tick'])
                    and (previous['end'] < x['begin'])
                    and (x['begin'] - previous['begin'] <= 1.75 * period)):
                delta = x[k] - previous[k]
                if k in ('rss', 'pss') or delta >= 0:
                    spans.append(x['begin'] - previous['end'])
                    increments.append(delta)
            previous = x
        result[k] = dict(points=len(valid),
            pairs=len(spans),
            covered_s=sum(spans),
            unsampled_s=duration - sum(spans),
            head_s=valid[0]['begin'] if valid else None,
            tail_s=duration - valid[-1]['end'] if valid else None)
        if k in ('rss', 'pss'):
            result[k]['sampled_peak_bytes'] = max((x[k] for x in valid), default=None)
        else:
            result[k]['observed_delta'] = sum(increments) if increments else None
    return result

def start_probe(pid, path, mode, interval, start):
    report = dict(device_mode=mode,
        status='diagnostic_only',
        root_pid=pid,
        period=interval,
        clock='monotonic relative to launch',
        clock_ticks_hz=HZ,
        identity='proc_dirfd+start_tick+uid+ppid' + ('+pidfd' if hasattr(os, 'pidfd_open') else ''),
        scope='root only metrics, opportunistic verified descendants listed separately, no aggregation',
        not_queried=['gpu', 'vram', 'network', 'host resources', 'device throughput', 'NFS RPC'],
        device_sharing='unknown',
        file=str(path.with_suffix('.process.jsonl')))
    worker = None
    try:
        if mode != 'process-cpu':
            raise ValueError('requires process-cpu')
        worker = Probe(pid, start, interval)
        worker.worker.start()
    except Exception as e:
        if worker is not None:
            worker.root.close()
        report.update(status='diagnostic_unavailable', error=type(e).__name__)
        return (None, report)
    return (worker, report)

def stop_probe(p, r, duration):
    if p is None:
        return
    st = clock()
    p.stop.set()
    p.worker.join(timeout=0.2)
    if duration is None or p.worker.is_alive():
        r.update(status='diagnostic_abandoned', reason='launcher_interrupted' if duration is None else 'stop_timeout')
        return
    try:
        rows = [[row for row in frame if 0 <= row['begin'] <= row['end'] <= duration] for frame in p.ticks]
        r.update(observer_thread_cpu_s=p.cpu,
            frames=len(rows),
            issues=dict(p.errors),
            root=report(rows, duration, p.period),
            exit_boundary=duration,
            discarded=sum((len(f) - len(g) for (f, g) in zip(p.ticks, rows))))
        with Path(r['file']).open('x') as f:
            for (i, frame) in enumerate(rows):
                f.write(json.dumps(dict(sample=i, processes=frame), separators=(',', ':')) + '\n')
            f.write(json.dumps(dict(event='wait4_return', at=duration, processes=[])) + '\n')
    except Exception as e:
        r.update(status='diagnostic_partial', error=type(e).__name__)
    r['finish_s'] = clock() - st

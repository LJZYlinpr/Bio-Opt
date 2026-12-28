"""Run a trusted adapter in its target environment. Compatible with Python 3.8."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import statistics
import struct
import sys
import time
import traceback
from contextlib import contextmanager


# Capture at worker startup, before the adapter is imported.
WORKER_HASHSEED = os.environ.get("PYTHONHASHSEED")


def save(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)+"\n", encoding="utf8")
    tmp.replace(path)


def trace_id(event):
    """Bind a completed profile to its own sample, even if seed unions overlap."""
    data = json.dumps(event, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(data.encode("ascii")).hexdigest()


def digest(value, evidence=None):
    """Include container boundaries, array dtype, axes and raw values."""
    h = hashlib.sha256()

    def add(tag, data=b""):
        h.update(tag + struct.pack(">Q", len(data)))
        h.update(data)

    def visit(v):
        if v is None:
            add(b"N")
        elif type(v) is str:
            add(b"S", v.encode("utf8"))
        elif type(v) is bytes:
            add(b"B", v)
        elif type(v) is bool:
            add(b"T" if v else b"F")
        elif type(v) is int:
            add(b"I", str(v).encode())
        elif type(v) is float:
            add(b"D", struct.pack(">d", v))
        elif isinstance(v, dict):
            add(b"{")
            for k, x in v.items():
                visit(k)
                visit(x)
            add(b"}")
        elif isinstance(v, (tuple, list)):
            add(b"(" if isinstance(v, tuple) else b"[")
            for x in v:
                visit(x)
            add(b")" if isinstance(v, tuple) else b"]")
        else:
            import numpy as np
            if not isinstance(v, (np.ndarray, np.generic)) or np.ma.isMaskedArray(v):
                raise TypeError("Return typed arrays, labels and scalars explicitly: "+str(type(v)))
            # np.asarray widens a zero-length character scalar. Its resulting
            # bytes can be identical to those of a single NUL code unit.
            if type(v) in (np.str_, np.bytes_):
                if evidence is not None:
                    evidence["numpy_chars"] += 1
                add(b"U" if type(v) is np.str_ else b"Y", v.dtype.str.encode())
                visit(len(v))
                add(b"X", memoryview(v).tobytes())
                return
            if isinstance(v, np.generic) and v.dtype.kind in "US":
                raise TypeError("Return standard NumPy character scalars explicitly")
            a = np.asarray(v)
            add(b"A" if isinstance(v, np.ndarray) else b"G", repr(a.dtype.descr).encode())
            visit(a.shape)
            if a.dtype.hasobject:
                if a.dtype.fields:
                    raise TypeError("Split structured object arrays into named columns")
                for x in a.flat:
                    visit(x)
            else:
                add(b"X", a.tobytes(order="C"))
    visit(value)
    return h.hexdigest()


@contextmanager
def stage(name):
    path = os.environ.get("BIOOPT_WATCH_STAGES")
    row = dict(name=name, start=time.time(), pid=os.getpid(), complete=False)
    try:
        yield
        row["complete"] = True
    finally:
        if path:
            row["end"] = time.time()
            try:
                with open(path, "a", encoding="utf8") as stream:
                    stream.write(json.dumps(row)+"\n")
            except OSError:
                pass


class Blocked(Exception):
    """Adapter cannot exercise this case in the current environment."""


def evaluate(adapter, case, meta, spec, index, base):
    row = dict(case=case, label=meta["label"], features=meta["features"],
               candidate=meta.get("candidate", ""), samples=[], observed=[], modes={},
               trace_version=2, digest_version=2, trace_calls=[], candidate_observed=[],
               candidate_modes={}, worker_hashseed=WORKER_HASHSEED)
    if meta.get("blocked"):
        return dict(row, status="blocked", error=meta["blocked"])
    observed, modes = set(), {}
    samples = row["samples"]

    def trace(frame, event, arg):
        if event != "call":
            return
        c = frame.f_code
        ident = index.get((c.co_filename, c.co_firstlineno, c.co_name))
        if ident:
            observed.add(ident)
            for k in ("mode", "cv_mode", "syn_mode", "operation", "layer_key", "model"):
                if k in c.co_varnames[:c.co_argcount+c.co_kwonlyargcount]:
                    val = frame.f_locals.get(k)
                    if isinstance(val, str):
                        modes.setdefault(ident+"."+k, set()).add(val)

    def call(variant, seed, phase, profile=False):
        if profile:
            observed.clear()
            modes.clear()
            event = dict(seed=seed, variant=variant, phase=phase, complete=False, observed=[], modes={})
            row["trace_calls"].append(event)
        name = "%s/%s/%s/%s" % (case, seed, phase, variant)
        cwd = Path.cwd()
        work = base / ("call-%04d" % len(samples))
        work.mkdir()
        os.chdir(str(work))
        old = sys.getprofile()
        try:
            with stage(name):
                if profile:
                    sys.setprofile(trace)
                try:
                    t = time.perf_counter()
                    value = adapter.run(case, variant, seed)
                    dt = time.perf_counter()-t
                finally:
                    if profile:
                        sys.setprofile(old)
            if isinstance(value, dict) and isinstance(value.get("status"),str) and value["status"]=="blocked":
                raise Blocked(str(value.get("reason",case)))
            if value is None or (isinstance(value, (dict, list, tuple)) and not value):
                raise ValueError("Missing output for verification")
            evidence = {"numpy_chars": 0}
            fingerprint = digest(value, evidence)
            samples.append(dict(variant=variant, seed=seed, phase=phase, seconds=dt,
                                sha256=fingerprint, profiled=profile, **evidence))
            if profile:
                event["complete"] = True
            return fingerprint
        finally:
            os.chdir(str(cwd))
            if profile:
                event.update(observed=sorted(observed), modes={k: sorted(v) for k,v in modes.items()})
                if event["complete"]:
                    samples[-1]["trace_id"] = trace_id(event)
                prefix = "candidate_" if variant == "candidate" else ""
                row[prefix+"observed"] = sorted(set(row[prefix+"observed"]) | observed)
                aggregate = row[prefix+"modes"]
                for key, values in modes.items():
                    aggregate[key] = sorted(set(aggregate.get(key, [])) | values)

    pairs = []
    row["pairs"] = pairs
    phase = "baseline"
    try:
        for seed in spec["seeds"]:
            phase = "baseline"
            expected = call("baseline", seed, "trace", True)
            if call("baseline", seed, "repeat") != expected:
                return dict(row, status="unstable", error="baseline A/A mismatch")
            if not row["candidate"]:
                continue
            phase = "candidate"
            if call("candidate", seed, "warmup", True) != expected:
                return dict(row, status="mismatch", error="candidate warmup mismatch")
            for i in range(spec["pairs"]):
                order = ["baseline", "candidate"]
                if i % 2:
                    order.reverse()
                pair = dict(seed=seed, order=order)
                for phase in order:
                    got = call(phase, seed, "pair%d" % i)
                    if got != expected:
                        return dict(row, status="unstable" if phase=="baseline" else "mismatch",
                                    error=phase+" digest changed")
                    pair[phase] = samples[-1]["seconds"]
                pair["ratio"] = pair["baseline"]/max(pair["candidate"], 1e-12)
                pairs.append(pair)
        if not row["observed"]:
            return dict(row, status="untraced", error="No selected source function observed in this process")
        if not pairs:
            return dict(row, status="baseline_only")
        gains = [p["ratio"] for p in pairs]
        median = statistics.median(gains)
        return dict(row, status="screen_gain" if min(gains)>1 and median>=1.03 else "no_clear_gain",
                    median_paired_ratio=median, min_ratio=min(gains), max_ratio=max(gains))
    except Blocked as e:
        return dict(row, status="blocked", error=str(e)[:1000])
    except (Exception, SystemExit) as e:
        traceback.print_exc()
        return dict(row, status=phase+"_error", error=type(e).__name__+": "+str(e)[:1000])


def main(job):
    spec = json.loads(job.read_text(encoding="utf8"))
    root = Path(spec["source"])
    adapter_file = Path(spec["adapter"])
    out = job.parent
    sys.path[:0] = [str(adapter_file.parent), str(root/"src"), str(root)]
    code = importlib.util.spec_from_file_location("fc_adapter", str(adapter_file))
    adapter = importlib.util.module_from_spec(code)
    sys.modules[code.name] = adapter
    with stage("adapter_import"):
        code.loader.exec_module(adapter)
    cases = adapter.CASES
    if not isinstance(cases, dict) or not cases:
        raise ValueError("Adapter must provide a nonempty CASES mapping")
    for k, meta in cases.items():
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,99}", k):
            raise ValueError("Invalid case ID: "+str(k))
        if not meta.get("label") or not isinstance(meta.get("features"), list) or not meta["features"]:
            raise ValueError("Missing label or features: "+k)
    if set(spec["cases"])-set(cases):
        raise ValueError("Unknown case filter")
    registry = out/"registry.json"
    if registry.exists() and json.loads(registry.read_text(encoding="utf8")) != cases:
        raise ValueError("Adapter registry changed")
    save(registry, cases)
    index = {(str(root/x["file"]), x["start"], x["name"].split(".")[-1]): key
             for key, x in spec["functions"].items()}
    for key, meta in cases.items():
        if spec["cases"] and key not in spec["cases"]:
            continue
        target = out/"cases"/(key+".json")
        if target.exists():
            continue
        print("START", key, flush=True)
        base = out/"scratch"/key/job.stem
        base.mkdir(parents=True)
        save(out/"current.json", dict(case=key, attempt=job.stem))
        result = evaluate(adapter, key, meta, spec, index, base)
        save(target, result)
        print("RESULT", key, result["status"], result.get("error",""), flush=True)


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())

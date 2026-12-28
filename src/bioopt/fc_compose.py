"""Opt-in differential checks for two interacting changes in a trusted adapter.

Keep this file directly executable in the adapter's interpreter. Only NumPy
values require NumPy in that interpreter. This is not a security sandbox.
"""
import hashlib
import importlib.util
import json
import os
import random
from pathlib import Path
import signal
import struct
import subprocess
import sys
import tempfile

SECTIONS = ("inputs", "intermediate", "final", "effects", "state")
ARMS = ("O", "A", "B", "A+B")


def sha(path):
    with path.open("rb") as stream:
        h = hashlib.sha256()
        for part in iter(lambda: stream.read(1 << 20), b""):
            h.update(part)
    return h.hexdigest()


class EvidenceError(Exception):
    def __init__(self, reason, **detail):
        super().__init__(reason)
        self.detail = dict(reason=reason, **detail)


class InjectedError(Exception):
    pass


def require(ok, reason, **detail):
    if not ok:
        raise EvidenceError(reason, **detail)


def snapshot(value):
    """Freeze a typed value immediately, so later writes cannot change the oracle."""
    t = type(value)
    tag, payload, children = t.__name__, b"", ()
    if value is None:
        pass
    elif t is bytes:
        payload = value
    elif t is str:
        payload = value.encode("utf-8", "surrogatepass")
    elif t in (bool, int):
        payload = str(value).encode("ascii")
    elif t is float:
        payload = struct.pack(">d", value)
    elif t is complex:
        payload = struct.pack(">dd", value.real, value.imag)
    elif t in (dict, list, tuple):
        if t is dict:
            require(all(type(k) is str for k in value), "string_keys_required")
            pairs = value.items()
        else:
            pairs = enumerate(value)
        children = tuple((k, snapshot(v)) for k, v in pairs)
    else:
        if "numpy" not in sys.modules:
            raise EvidenceError("unsupported_value", kind=tag)
        import numpy as np
        require(t is np.ndarray or isinstance(value, np.generic), "unsupported_value", kind=tag)
        # asarray widens empty NumPy strings to one code unit. Preserve
        # the original scalar dtype and logical length, including final NULs.
        a = value
        require(not a.dtype.hasobject and a.dtype.metadata is None and
                a.dtype.fields is None and not np.ma.isMaskedArray(value),
                "split_object_masks_and_fields")
        if t is np.ndarray:
            layout = (a.strides, a.flags.writeable, a.flags.owndata,
                      a.flags.c_contiguous, a.flags.f_contiguous)
            tag = repr((tag, a.dtype.str, a.shape, layout))
        else:
            length = len(a) if a.dtype.kind in ("S", "U") else None
            tag = repr((tag, a.dtype.str, a.shape, length))
        payload = a.tobytes(order="C")
    h = hashlib.sha256()
    for block in (tag.encode(), payload):
        h.update(struct.pack(">Q", len(block)))
        h.update(block)
    for k, child in children:
        name = repr(k).encode("utf-8", "surrogatepass")
        h.update(struct.pack(">Q", len(name)))
        h.update(name)
        h.update(child[0])
    return h.digest(), tag, payload, children


def compare(left, right, path):
    if left[0] == right[0]:
        return
    context = {"path": path, "expected_sha256": left[0].hex(), "actual_sha256": right[0].hex()}
    if left[1] != right[1]:
        reason = ("ndarray_contract" if left[1].startswith("('ndarray',")
                  and right[1].startswith("('ndarray',") else "type_or_shape")
        raise EvidenceError(reason, expected=left[1], actual=right[1], **context)
    if left[2] != right[2]:
        pos = next((i for i, (a, b) in enumerate(zip(left[2], right[2])) if a != b),
                   min(len(left[2]), len(right[2])))
        raise EvidenceError("value", first_byte=pos, **context)
    for j, ((k, x), (other, y)) in enumerate(zip(left[3], right[3])):
        require(k == other, "field_order", position=j, **context)
        compare(x, y, path + [k])
    raise EvidenceError("length", **context)


def substantive(value):
    """A mapping's keys and empty containers alone do not establish coverage."""
    if type(value) is dict:
        return any(substantive(v) for v in value.values())
    if type(value) in (list, tuple):
        return any(substantive(v) for v in value)
    if type(value) in (str, bytes):
        return bool(value)
    # Avoid importing NumPy for standard-library adapters.
    if "numpy" in sys.modules:
        import numpy as np
        if type(value) is np.ndarray:
            return value.size > 0
        if type(value) in (np.str_, np.bytes_):
            return len(value) > 0
    return value is not None


def observe(adapter, name, value):
    fields = adapter.FIELDS[name]
    require(type(value) is dict and set(value) == set(fields), "unobserved_fields", path=[name])
    for k, v in value.items():
        if name in ("intermediate", "final"):
            require(v is not None, "empty_field", path=[name, k])
            continue
        require(v is not None and not (type(v) in (str, bytes, list, dict, tuple) and not v),
                "empty_field", path=[name, k])
    return snapshot(value)


def sequence(seeds, reverse):
    """A/A, both single changes, interleaving, immediate O and post-error reuse."""
    first, second = ("B", "A") if reverse else ("A", "B")
    for seed in seeds:
        yield seed, "O", False
        yield seed, "O", False
    for i, seed in enumerate(seeds):
        other = seeds[(i + 1) % len(seeds)]
        for s, arm in [(seed, first), (seed, second), (seed, "A+B"), (seed, "O"),
                       (other, "A+B"), (seed, "A+B"), (seed, "O")]:
            yield s, arm, False
        for arm in ("O", first, second, "A+B"):
            yield seed, arm, True
            yield seed, "O", False
            yield seed, arm, False


# Opt-in. Only stable ndarray projections from a trusted adapter are supported.
_ALIAS_MAX = 16
_ALIAS_WORK = 256
_ALIAS_BYTES = 64 * 1024 * 1024
_ALIAS_SECTIONS = ("inputs", "intermediate", "final", "effects", "fault_effects")


def alias_entry(path, a):
    import numpy as np
    require(type(a) is np.ndarray and not a.dtype.hasobject and a.itemsize > 0,
            "alias_array_required", path=path)
    owner = a
    for _ in range(32):
        if owner.base is None:
            break
        require(type(owner.base) is np.ndarray, "alias_owner_unknown", path=path)
        owner = owner.base
    require(owner.base is None and owner.flags.owndata and not owner.dtype.hasobject
            and not owner.dtype.fields and owner.dtype.metadata is None
            and (owner.flags.c_contiguous or owner.flags.f_contiguous),
            "alias_owner_unknown", path=path)
    # Expose a bounded offset only within a proven NumPy owner. No addresses.
    offset = a.__array_interface__["data"][0] - owner.__array_interface__["data"][0]
    lo, hi = offset, offset
    if a.size:
        for count, step in zip(a.shape, a.strides):
            shift = (count - 1) * step
            lo += min(shift, 0)
            hi += max(shift, 0)
        hi += a.itemsize
    require(0 <= lo <= hi <= owner.nbytes, "alias_bounds_unknown", path=path)
    meta = (offset, owner.dtype.str, owner.shape, owner.strides, owner.flags.writeable,
            a.dtype.str, a.shape, a.strides, a.flags.writeable, a.flags.owndata)
    return path, a, owner, meta


def alias_relation(left, right):
    import numpy as np
    path, a, owner, _ = left
    other, b, second, _ = right
    try:
        overlap = np.shares_memory(a, b, max_work=_ALIAS_WORK)
    except (ArithmeticError, RuntimeError, ValueError, MemoryError) as exc:
        raise EvidenceError("alias_overlap_unknown", path=path, other=other,
                            kind=type(exc).__name__) from None
    require(type(overlap) is bool, "alias_overlap_unknown", path=path, other=other)
    return (a is b, owner is second, overlap,
            overlap and a.flags.writeable, overlap and b.flags.writeable)


class AliasAudit:
    def __init__(self, adapter):
        self.depth = vars(adapter).get("ALIAS_HISTORY", 1)
        require(type(self.depth) is int and self.depth in (1, 2), "alias_history_invalid")
        self.records = []
        spec = adapter.ALIAS_PATHS
        require(type(spec) is dict and spec and set(spec) <= set(_ALIAS_SECTIONS),
                "alias_contract")
        self.paths = {}
        for section in _ALIAS_SECTIONS:
            if section not in spec:
                continue
            paths = spec[section]
            require(type(paths) in (list, tuple) and 0 < len(paths) <= _ALIAS_MAX,
                    "alias_contract", section=section)
            selected = []
            for path in paths:
                require(type(path) in (tuple, list) and 0 < len(path) <= 16
                        and type(path[0]) is str and path[0].strip()
                        and all(type(k) is str or (type(k) is int and k >= 0) for k in path)
                        and tuple(path) not in selected, "alias_path_invalid", section=section)
                selected.append(tuple(path))
            self.paths[section] = tuple(selected)

        def count(name):
            return len(self.paths.get(name, ()))

        regular = sum(count(name) for name in ("intermediate", "final", "effects"))
        n_input = count("inputs")
        require(regular > 0 and regular + n_input >= 2, "alias_no_pairs")
        require(2*n_input + max(regular, count("fault_effects")) <= _ALIAS_MAX,
                "alias_limit", maximum=_ALIAS_MAX)
        self.baselines = {}
        self.previous = None
        self.live = {}

    def take(self, section, projection):
        self.live[section] = projection
        if self.depth == 2:
            self.preflight(self.collect(self.live, None, False))
        return projection

    def collect(self, live, result, fault):
        areas = dict(live)
        if not fault and result is not None:
            areas.update(result)
        entries = [alias_entry(p, a) for p, a in live.get("retained", ())]
        for section in ("before", *_ALIAS_SECTIONS):
            if section not in areas:
                continue
            for path in self.paths.get("inputs" if section == "before" else section, ()):
                v = areas[section]
                label = [section, *path]
                for key in path:
                    require((type(v) is dict and type(key) is str and key in v)
                            or (type(v) in (tuple, list) and type(key) is int and key < len(v)),
                            "alias_path_missing", path=label)
                    v = v[key]
                entries.append(alias_entry(label, v))
        return entries

    @staticmethod
    def unchanged(old, new, stage):
        require(len(old) == len(new), "alias_mutation", stage=stage)
        for a, b in zip(old, new):
            if a[0][0] == "inputs" and a[1] is not b[1]:
                raise EvidenceError("alias_input_projection_changed", path=a[0],
                                    observed="next_call" if stage == "previous" else "after_checks",
                                    hint="Return the same live ndarray on repeated inputs(case) projections. "
                                         "A changed binding alone does not identify the writer.")
            require(a[0] == b[0] and a[1] is b[1] and a[2] is b[2] and a[3] == b[3],
                    "alias_mutation", path=a[0], stage=stage)

    def evidence(self, row, entries, stage):
        meta = [(a[0], a[3]) for a in entries]
        pairs = [(a[0], b[0], alias_relation(a, b)) for i, a in enumerate(entries)
                 for b in entries[:i]]
        key = row["seed"], row["fault"], stage
        baseline = self.baselines.setdefault(key, (meta, pairs))
        for actual, expected, kind in ((meta, baseline[0], "layout"), (pairs, baseline[1], "relation")):
            require(len(expected) == len(actual), "alias_count", stage=stage)
            for e, a in zip(expected, actual):
                if e != a:
                    raise EvidenceError("alias_" + kind, stage=stage, path=a[0],
                                        other=a[1] if kind == "relation" else None,
                                        expected=e[-1], actual=a[-1])
        row.setdefault("aliases", {})[stage] = dict(
            arrays=len(entries), pairs=len(pairs), digest=snapshot((meta, pairs))[0].hex())

    def begin(self, row):
        initial = self.collect(self.live, None, False)
        self.evidence(row, initial, "before_run")
        # Retain each original leaf even if the adapter rebinds its input dict.
        self.live["retained"] = [(p, a) for p, a, _, _ in initial]
        del self.live["before"]

    def observe(self, row, result):
        self.current = self.collect(self.live, result, row["fault"])
        self.evidence(row, self.current, "fault" if row["fault"] else "success")

    @staticmethod
    def budget(entries):
        roots = {}
        logical = 0
        for path, a, root, _ in entries:
            roots[id(root)] = root.nbytes
            logical += a.nbytes
        total = logical + sum(roots.values())
        require(total <= _ALIAS_BYTES, "alias_history_budget", maximum=_ALIAS_BYTES,
                owners=sum(roots.values()), logical=logical)
        return total

    def preflight(self, entries):
        if self.depth == 2:
            # Budget the next two-slot state before taking any new payload.
            self.budget(entries + (self.records[-1][0] if self.records else []))

    def verify_retained(self, row, fresh):
        # Check that each retained view is still in the same live allocation's
        # bounds before reading any data. Only declared leaves are held at age 2.
        for age, (old, contents, arm) in enumerate(reversed(self.records), 1):
            live = [alias_entry(p, a) for p, a, _, _ in old]
            self.unchanged(old, live, "retained")
            self.budget(live)
            for (path, a, _, _), value in zip(live, contents):
                require(a.tobytes(order="C") == value, "alias_retained_value",
                        path=path, age=age, previous_arm=arm)
            if age == 2:
                self.independent(row, fresh, live, arm, age)
                row["alias_age2_pairs"] = len(fresh)*len(live)

    def retain(self, row, fresh):
        self.verify_retained(row, fresh)
        if len(self.records) == 2:
            self.records.pop(0)
        used = self.budget(fresh + (self.records[-1][0] if self.records else []))
        contents = [a.tobytes(order="C") for _, a, _, _ in fresh]
        self.records.append((fresh, contents, row["arm"]))
        row["alias_retained_bytes"] = used
        row["alias_checked_ages"] = min(row["step"], 2)

    @staticmethod
    def independent(row, fresh, retained, old_arm, age):
        for a in fresh:
            for b in retained:
                relation = alias_relation(a, b)
                if any(relation[:3]):
                    reason = ("alias_native_history_shared" if old_arm == row["arm"] == "O"
                              else "alias_independence_not_met")
                    raise EvidenceError(reason, path=a[0], previous=b[0], age=age,
                                        previous_arm=old_arm, actual=relation)

    def finish(self, row, result):
        fresh = self.collect(self.live, result, row["fault"])
        self.unchanged(self.current, fresh, "validator")
        if self.previous is not None:
            old_live, old_result, old_fault, old_arm, old_entries = self.previous
            retained = self.collect(old_live, old_result, old_fault)
            self.unchanged(old_entries, retained, "previous")
            self.independent(row, fresh, retained, old_arm, 1)
            row["alias_history_pairs"] = len(fresh)*len(retained)
        if self.depth == 2:
            self.retain(row, fresh)
        self.previous = self.live, result, row["fault"], row["arm"], fresh
        self.live = {}
        self.current = None

    def old_inputs(self, projection):
        self.previous[0]["inputs"] = projection
        if self.depth == 2:
            old_live, old_result, fault, _, _ = self.previous
            self.budget(self.collect(old_live, old_result, fault))
        return projection

    def contract(self):
        limits = (dict(retained_array_budget_bytes=_ALIAS_BYTES, max_pairs_per_step=653,
                       retained_checks="Original declared leaf bytes and layout at age two. "
                                       "Does not verify rebinding in older containers.")
                  if self.depth == 2 else dict(max_pairs_per_step=397))
        return dict(version=2, paths=self.paths, array_limit=_ALIAS_MAX, history_depth=self.depth,
                    scope="Declared ndarray paths and selected history depth only. "
                          "No checks for undeclared aliases or older requests.", **limits,
                    max_work=_ALIAS_WORK, history="independent_owners_required",
                    relation=["identity", "owner", "overlap", "left_writes_right", "right_writes_left"])


def exercise(adapter, seeds, reverse, rows, aliases=None):
    fields = adapter.FIELDS
    require(type(fields) is dict and set(fields) == set(SECTIONS), "missing_contract")
    for name, names in fields.items():
        require(type(names) in (tuple, list) and names
                and all(type(k) is str and k.strip() for k in names)
                and len(set(names)) == len(names), "invalid_contract", path=[name])
    def state():
        return observe(adapter, "state", adapter.observe())

    original = state()
    inputs, outputs, failures = {}, {}, {}
    post_inputs = {}
    missing = {(section, k) for section in ("intermediate", "final") for k in fields[section]}
    previous = None
    for seed, arm, fault in sequence(seeds, reverse):
        row = dict(seed=seed, arm=arm, fault=fault, trace=[], step=len(rows))
        rows.append(row)
        compare(original, state(), ["state", "before_prepare"])
        case = adapter.prepare(seed)
        if aliases is not None:
            before = observe(adapter, "inputs", aliases.take("before", adapter.inputs(case)))
            aliases.begin(row)
        else:
            before = observe(adapter, "inputs", adapter.inputs(case))
        row["inputs"] = before[0].hex()
        if seed not in inputs:
            require(not any(before[0] == v[0] for v in inputs.values()), "seed_inputs_identical")
            inputs[seed] = before
        compare(inputs[seed], before, ["inputs"])
        compare(original, state(), ["state", "before_run"])
        injected = []

        def hit(component, branch):
            row["trace"].append([component, branch])

        def fail():
            injected.append(len(row["trace"]))
            raise InjectedError("BioOpt controlled fault")

        result = None
        try:
            result = adapter.run(case, arm, hit, fail if fault else None)
        except InjectedError:
            require(fault and injected == [2], "unexpected_fault")
        else:
            require(not fault and not injected, "fault_not_propagated")
        expected = [[c, "fast" if c in arm else "baseline"] for c in ("A", "B")]
        require(row["trace"] == expected, "branch_miss", expected=expected)
        after = state()
        row["state"] = after[0].hex()
        compare(original, after, ["state", "after_fault" if fault else "after_run"])
        if aliases is not None:
            post = observe(adapter, "inputs", aliases.take("inputs", adapter.inputs(case)))
        else:
            post = observe(adapter, "inputs", adapter.inputs(case))
        row["inputs_after"] = post[0].hex()
        # The O arm is first for each seed on both success and failure.
        # Native in-place writes are valid when their projections match O.
        compare(post_inputs.setdefault((seed, fault), post), post,
                ["inputs_after_fault" if fault else "inputs_after_run"])
        if fault:
            if aliases is not None:
                effects = observe(adapter, "effects", aliases.take("fault_effects", adapter.fault_effects(case)))
                aliases.observe(row, result)
            else:
                effects = observe(adapter, "effects", adapter.fault_effects(case))
            row["fault_effects"] = effects[0].hex()
            compare(failures.setdefault(seed, effects), effects, ["fault_effects"])
        else:
            require(type(result) is dict and set(result) == set(SECTIONS[1:4]), "missing_section")
            if aliases is not None and aliases.depth == 2:
                aliases.preflight(aliases.collect(aliases.live, result, False))
            evidence = {k: observe(adapter, k, result[k]) for k in SECTIONS[1:4]}
            row["digests"] = {k: v[0].hex() for k, v in evidence.items()}
            for section in ("intermediate", "final"):
                for name, value in result[section].items():
                    if substantive(value):
                        missing.discard((section, name))
            baseline = outputs.setdefault(seed, evidence)
            for k in evidence:
                compare(baseline[k], evidence[k], [k])
            if aliases is not None:
                aliases.observe(row, result)
            require(adapter.validate(case, result) is True, "validator_rejected")
            require(type(result) is dict and set(result) == set(evidence), "validator_mutation")
            if aliases is not None and aliases.depth == 2:
                aliases.preflight(aliases.collect(aliases.live, result, False))
            for k in evidence:
                compare(evidence[k], snapshot(result[k]), ["validator_mutation", k])
        if aliases is not None:
            current_projection = aliases.take("inputs", adapter.inputs(case))
            compare(post, observe(adapter, "inputs", current_projection), ["validator_input_mutation"])
            del current_projection
        else:
            compare(post, observe(adapter, "inputs", adapter.inputs(case)), ["validator_input_mutation"])
        if previous is not None:
            old_case, old_inputs, old_result, old_snapshot = previous
            if aliases is not None:
                retained = aliases.old_inputs(adapter.inputs(old_case))
                compare(old_inputs, observe(adapter, "inputs", retained), ["previous_input"])
                del retained
            else:
                compare(old_inputs, observe(adapter, "inputs", adapter.inputs(old_case)), ["previous_input"])
            if old_result is not None:
                compare(old_snapshot, snapshot(old_result), ["previous_result"])
            del old_case, old_inputs, old_result, old_snapshot
            row["previous_checked"] = True
        if aliases is not None:
            aliases.finish(row, result)
        previous = case, post, result, snapshot(result) if result is not None else None
        compare(original, state(), ["state", "after_check"])
        row["passed"] = True
    if missing:
        raise EvidenceError("empty_field", path=list(sorted(missing)[0]))


def worker(path, destination, seeds, reverse):
    result = {"rows": [], "status": "incomplete"}
    try:
        random.seed(0)
        sys.path.insert(0, str(path.parent))
        spec = importlib.util.spec_from_file_location("compose_adapter", path)
        adapter = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = adapter
        spec.loader.exec_module(adapter)
        require("ALIAS_HISTORY" not in vars(adapter) or "ALIAS_PATHS" in vars(adapter),
                "alias_history_requires_paths")
        if "ALIAS_PATHS" in vars(adapter):
            result["alias_contract"] = {"version": 2}
            aliases = AliasAudit(adapter)
            result["alias_contract"] = aliases.contract()
            exercise(adapter, seeds, reverse, result["rows"], aliases)
        else:
            exercise(adapter, seeds, reverse, result["rows"])
        result["status"] = "verified_for_cases"
    except EvidenceError as error:
        result["first_difference"] = error.detail
        result["status"] = "failed"
    except Exception as error:
        import traceback
        traceback.print_exc()
        result["first_difference"] = {"reason": "adapter_error", "kind": type(error).__name__}
    destination.write_text(json.dumps(result, allow_nan=False), encoding="utf8")


def launch(args, seeds, index, output):
    adapter = args.adapter.resolve()
    with tempfile.TemporaryDirectory(prefix="bioopt-compose-") as tmp:
        root = Path(tmp)
        destination = root / "result.json"
        command = [str(args.python.absolute()), "-B", str(Path(__file__).resolve()),
                   str(adapter), str(destination), json.dumps(seeds), str(index)]
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONOPTIMIZE="0",
                   PYTHONHASHSEED="0", TMPDIR=str(root))
        with (output / ("worker-%d.log" % index)).open("xb") as log:
            proc = subprocess.Popen(command, cwd=root, env=env, stdin=subprocess.DEVNULL,
                                    stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
            try:
                rc = proc.wait(timeout=args.timeout)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                proc.wait()
                return {"status": "incomplete", "first_difference": {"reason": "timeout"}}
        if rc or not destination.is_file():
            return {"status": "incomplete", "first_difference": {"reason": "worker_exit", "code": rc}}
        result = json.loads(destination.read_text(encoding="utf8"))
        if result.get("status") == "verified_for_cases":
            planned = list(sequence(seeds, bool(index)))
            actual = [(r["seed"], r["arm"], r["fault"]) for r in result["rows"] if r.get("passed")]
            if planned != actual:
                return {"status": "incomplete", "first_difference": {"reason": "missing_steps"}}
        return result


def check(args):
    seeds = args.seed or [17, 23]
    if (len(set(seeds)) != len(seeds) or len(seeds) < 2 or args.timeout < 1 or
            any(s < 0 or s >= 2**32 for s in seeds)):
        raise ValueError("Use at least two distinct uint32 seeds and a positive timeout")
    files = [args.adapter, *args.pin, Path(__file__)]
    def pins():
        return {str(p.absolute()): sha(p) if p.is_file() else None for p in files}

    before = pins()
    if None in before.values() or not args.python.is_file():
        raise ValueError("Missing Python, adapter or pinned file")
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    report = dict(schema="bioopt-fc-compose-2", seeds=seeds, pins=before,
                  input_checks="Same seeded initial, success and fault projections as O. Validators read-only.",
                  history="Previous declared input and returned result must remain stable through next call.",
                  output_checks="Each intermediate and final field needs a nonempty witness across seeds.",
                  ndarray_fields=["dtype", "shape", "strides", "writeable", "owndata",
                                  "c_contiguous", "f_contiguous", "logical_C_bytes"],
                  aliasing="Requires explicit observation by adapter.",
                  python=str(args.python.absolute()), workers=[], status="incomplete",
                  scope="Declared contract and tested calls only. No performance or archive decision.")
    for index, order in enumerate([seeds, seeds[::-1]]):
        if pins() != before:
            break
        report["workers"].append(launch(args, order, index, out))
    error = None
    contracts = [worker.get("alias_contract") for worker in report["workers"]]
    if any(contracts):
        report["aliasing"] = ("Explicit live ndarray projections only. Independent owners required "
                              "within the declared history depth. Older calls are out of scope.")
        report["alias_contract"] = next(v for v in contracts if v)
    if pins() != before or len(report["workers"]) != 2:
        error = {"reason": "source_changed"}
    else:
        observed = {}
        for j, run in enumerate(report["workers"]):
            if run["status"] != "verified_for_cases":
                error = dict(run["first_difference"], worker=j, step=len(run.get("rows", [])) - 1)
                report["status"] = run["status"]
                break
            if contracts[j] != contracts[0]:
                error = {"reason": "alias_contract_drift", "worker": j}
                report["status"] = "failed"
                break
            for row in run["rows"]:
                key = (row["seed"], row["fault"])
                observation = [row.get(v) for v in ("inputs", "inputs_after", "state", "digests", "fault_effects")]
                if contracts[j]:
                    if not row.get("aliases"):
                        error = {"reason": "alias_missing", "worker": j, "step": row["step"]}
                        report["status"] = "incomplete"
                        break
                    observation.append(row["aliases"])
                if observed.setdefault(key, observation) != observation:
                    error = {"reason": "process_drift", "worker": j, "step": row["step"]}
                    report["status"] = "failed"
                    break
            if error:
                break
    if error:
        report["first_difference"] = error
    else:
        report["status"] = "verified_for_cases"
    path = out / "compose.json"
    with path.open("x", encoding="utf8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2, allow_nan=False)
        f.write("\n")
    return dict(status=report["status"], report=str(path), first_difference=error)


if __name__ == "__main__":
    worker(Path(sys.argv[1]), Path(sys.argv[2]), json.loads(sys.argv[3]), bool(int(sys.argv[4])))

"""Static API triage and follow-up comparison for BioOpt FC. Never import the target."""
import ast
import math
import re
import statistics
from collections import Counter, defaultdict
from pathlib import Path

from .fc_worker import trace_id

PAIRED = frozenset({"screen_gain", "no_clear_gain"})


def stub(node):
    body = node.body
    if ast.get_docstring(node, clean=False) is not None:
        body = body[1:]
    if len(body) == 1 and isinstance(body[0], ast.Raise):
        e = body[0].exc
        e = e.func if isinstance(e, ast.Call) else e
        return isinstance(e, ast.Name) and e.id == "NotImplementedError"
    return all(isinstance(x, ast.Pass) or
               (isinstance(x, ast.Expr) and isinstance(x.value, ast.Constant)
                and x.value.value is Ellipsis) for x in body)


def main_guard(parent, node):
    """Recognize direct script-local definitions under a conventional main guard."""
    if not isinstance(parent, ast.If) or node not in parent.body:
        return False
    test = parent.test
    if not isinstance(test, ast.Compare) or len(test.ops)!=1 or not isinstance(test.ops[0],ast.Eq):
        return False
    left,right = test.left,test.comparators[0]
    if isinstance(right,ast.Name):
        left,right = right,left
    return (isinstance(left,ast.Name) and left.id=="__name__" and
            isinstance(right,ast.Constant) and right.value=="__main__")


def catalog(source, functions):
    """Classify AU definitions by syntax. Public names are leads, not guaranteed exports."""
    by_file = defaultdict(dict)
    for key, item in functions.items():
        by_file[item["file"]][(item["start"], item["name"].split(".")[-1])] = key
    result = {}
    defs = (ast.FunctionDef, ast.AsyncFunctionDef)
    for file, idx in by_file.items():
        try:
            tree = ast.parse((Path(source)/file).read_bytes())
        except (SyntaxError, UnicodeError, LookupError, ValueError):
            continue
        parents = {c:n for n in ast.walk(tree) for c in ast.iter_child_nodes(n)}
        # Only compare direct definitions in the same lexical body, not branches of an if.
        last = {}
        for parent in ast.walk(tree):
            if isinstance(parent, (ast.Module, ast.ClassDef)):
                for n in parent.body:
                    if isinstance(n, defs) and not n.decorator_list:
                        last[parent, n.name] = n
        for n in ast.walk(tree):
            if not isinstance(n, defs):
                continue
            start = min([n.lineno]+[x.lineno for x in n.decorator_list])
            key = idx.get((start, n.name))
            if not key:
                continue
            dec = {ast.unparse(x).split(".")[-1] for x in n.decorator_list}
            parent = parents[n]
            scope = parent
            while not isinstance(scope, (ast.Module, ast.ClassDef, *defs)):
                scope = parents[scope]
            attr = bool(dec & {"property", "setter", "deleter", "getter", "cached_property"})
            if attr:
                kind = "property"
            elif "overload" in dec or file.endswith(".pyi"):
                kind = "signature"
            elif not n.decorator_list and last.get((parent,n.name),n) is not n:
                kind = "earlier_definition"
            elif stub(n):
                kind = "stub"
            elif main_guard(parent,n):
                kind = "script_only"
            elif isinstance(scope, defs):
                kind = "nested"
            elif n.name.startswith("__") and n.name.endswith("__"):
                kind = "special_method"
            elif n.name.startswith("_") or (isinstance(scope, ast.ClassDef) and scope.name.startswith("_")):
                kind = "internal"
            else:
                kind = "public_name"
            result[key] = dict(category=kind, parameters=ast.unparse(n.args),
                               owner=scope.name if isinstance(scope, ast.ClassDef) else None)
    for k in functions:
        result.setdefault(k, dict(category="manual", parameters=None, owner=None))
    return result


def validate_traces(row, spec, meta):
    """Require a matching trace for every profiled call, including failure prefixes."""
    def check(ok):
        if not ok:
            raise ValueError("Conflicting or incomplete trace evidence for "+row["case"])

    fields = ("trace_version", "digest_version", "worker_hashseed")
    extra = ("trace_calls", "candidate_observed", "candidate_modes")
    samples = row["samples"]
    if not any(k in spec for k in fields):
        check(not any(k in row for k in fields+extra))
        check(not any("numpy_chars" in s or "trace_id" in s or (s["variant"] == "candidate" and s["profiled"])
                      for s in samples))
        return False
    check(all(row.get(k) == spec.get(k) == value for k, value in zip(fields, (2, 2, "42"))))
    check(row["candidate"] == meta.get("candidate", ""))
    seeds, count = spec["seeds"], spec["pairs"]
    check(seeds and len(seeds) == len(set(seeds)) and count >= 2 and not count % 2)

    def schedule():
        for seed in seeds:
            yield seed, "baseline", "trace"
            yield seed, "baseline", "repeat"
            if row["candidate"]:
                yield seed, "candidate", "warmup"
                for i in range(count):
                    for side in (("candidate", "baseline") if i % 2 else ("baseline", "candidate")):
                        yield seed, side, "pair%d" % i

    plan = schedule()
    expected = []
    chars, references = {}, {}
    for s in samples:
        call = next(plan, None)
        check(call == (s["seed"], s["variant"], s["phase"]))
        check(s["profiled"] is (s["phase"] in ("trace", "warmup")))
        check(type(s["numpy_chars"]) is int and s["numpy_chars"] >= 0)
        check(chars.setdefault(s["sha256"], s["numpy_chars"]) == s["numpy_chars"])
        if s["phase"] == "trace":
            references[s["seed"]] = s["sha256"]
        if s["profiled"]:
            expected.append((*call, True, s["trace_id"]))
        else:
            check("trace_id" not in s)
    following = next(plan, None)
    if meta.get("blocked"):
        check(not samples and row["status"] == "blocked")
    elif row["status"] in PAIRED | {"baseline_only", "untraced"}:
        check(following is None)
    elif row["status"] in ("blocked", "baseline_error", "candidate_error"):
        check(following and row["status"] in ("blocked", following[1]+"_error"))
        if following[2] in ("trace", "warmup"):
            expected.append((*following, False, None))
    else:
        check(samples and row["status"] in ("mismatch", "unstable"))
        last = samples[-1]
        check(last["variant"] == ("candidate" if row["status"] == "mismatch" else "baseline"))
        check(last["sha256"] != references[last["seed"]])
    # No execution may continue past the first changed output.
    prefix = samples[:-1] if row["status"] in ("unstable", "mismatch") else samples
    if row["status"] not in PAIRED | {"baseline_only"}:
        check(all(s["sha256"] == references[s["seed"]] for s in prefix))
    events = row["trace_calls"]
    check(isinstance(events, list) and len(events) == len(expected))
    hits = {"baseline": set(), "candidate": set()}
    modes = {arm: defaultdict(set) for arm in hits}
    for event, call in zip(events, expected):
        check((event["seed"], event["variant"], event["phase"]) == call[:3])
        check(event["complete"] is call[3])
        if event["complete"]:
            check(trace_id(event) == call[4])
        ids = event["observed"]
        check(ids == sorted(set(ids)) and set(ids) <= spec["functions"].keys())
        hits[call[1]].update(ids)
        check(type(event["modes"]) is dict)
        for k, values in event["modes"].items():
            ident, _, arg = k.rpartition(".")
            check(ident in ids and arg in {"mode","cv_mode","syn_mode","operation","layer_key","model"})
            check(values and values == sorted(set(values)) and all(type(x) is str for x in values))
            modes[call[1]][k].update(values)
    if row["status"] == "untraced":
        check(not hits["baseline"])
    for prefix, side in (("", "baseline"), ("candidate_", "candidate")):
        check(row[prefix+"observed"] == sorted(hits[side]))
        check(row[prefix+"modes"] == {k:sorted(v) for k,v in modes[side].items()})
    return True


def trace_report(cases, functions):
    """Compare only complete passing paths. Keep partial calls as observations."""
    by_case, attempted = {}, defaultdict(list)
    known = []
    for name, row in cases.items():
        if "trace_version" not in row:
            by_case[name] = dict(status="unknown", reason="legacy")
            continue
        for key in row["candidate_observed"]:
            attempted[key].append(name)
        if not row["candidate"] or row["status"] not in PAIRED or any(
                not call["observed"] for call in row["trace_calls"]):
            reason = ("no_candidate" if not row["candidate"] else
                      "not_paired" if row["status"] not in PAIRED else "no_indexed_call")
            by_case[name] = dict(status="unknown", reason=reason)
            continue
        known.append(name)
        a, b = set(row["observed"]), set(row["candidate_observed"])
        by_case[name] = dict(status="compared", baseline_only=sorted(a-b),
                             candidate_only=sorted(b-a), shared=sorted(a & b))
    indexed = set(functions)
    for name in known:
        indexed.difference_update(cases[name]["observed"], cases[name]["candidate_observed"])
    return dict(cases=by_case, candidate_hits=dict(attempted), compared=known,
                unseen_in_compared=sorted(indexed) if known else None,
                scope="Python calls sampled on baseline trace and candidate warmup. "
                      "Hits include failed attempts and do not identify fast paths or speedups.")


def validate_pass(row, spec, meta):
    """Rebuild passing A/A and A/B decisions from the ordered measurement record."""
    dual = validate_traces(row, spec, meta)
    if row["status"] not in PAIRED | {"baseline_only"}:
        return
    paired = row["status"] in PAIRED
    if not row["observed"] or not set(row["observed"]) <= spec["functions"].keys():
        raise ValueError("Invalid coverage evidence for "+row["case"])
    if paired != bool(meta.get("candidate")) or row["candidate"] != meta.get("candidate",""):
        raise ValueError("Receipt candidate differs from registry for "+row["case"])
    seeds, count = spec["seeds"], spec["pairs"]
    if not seeds or len(set(seeds)) != len(seeds) or count < 2 or count % 2:
        raise ValueError("Invalid design for "+row["case"])
    samples = iter(row["samples"])
    pairs = []
    for seed in seeds:
        expected = None
        def take(variant, phase):
            nonlocal expected
            sample = next(samples, None)
            if not sample or (sample["variant"],sample["phase"],sample["seed"],sample["profiled"]) != (
                    variant,phase,seed,phase=="trace" or (dual and phase=="warmup")):
                raise ValueError("Missing or misordered sample for "+row["case"])
            if expected is None:
                expected = sample["sha256"]
            if not re.fullmatch("[0-9a-f]{64}",expected) or sample["sha256"] != expected:
                raise ValueError("Inconsistent output digests for "+row["case"])
            value = sample["seconds"]
            if not math.isfinite(value) or value < 0:
                raise ValueError("Invalid timing for "+row["case"])
            return value

        take("baseline","trace")
        take("baseline","repeat")
        if not paired:
            continue
        take("candidate","warmup")
        for i in range(count):
            order = ["baseline","candidate"] if i%2==0 else ["candidate","baseline"]
            pair = dict(seed=seed, order=order)
            for variant in order:
                pair[variant] = take(variant,"pair%d" % i)
            pair["ratio"] = pair["baseline"]/max(pair["candidate"],1e-12)
            pairs.append(pair)
    if next(samples, None) is not None or pairs != row["pairs"]:
        raise ValueError("Inconsistent pair timings for "+row["case"])
    if paired:
        gains = [x["ratio"] for x in pairs]
        median = statistics.median(gains)
        gain = min(gains)>1 and median>=1.03
        if (gain != (row["status"]=="screen_gain") or median != row["median_paired_ratio"]
                or min(gains)!=row["min_ratio"] or max(gains)!=row["max_ratio"]):
            raise ValueError("Inconsistent speed screen for "+row["case"])


def same_baseline(old, new):
    """Require both complete A/A replicates under every original seed, in both records."""
    def signatures(row):
        groups = defaultdict(dict)
        for sample in row["samples"]:
            if sample["variant"] == "baseline" and sample["phase"] in ("trace","repeat"):
                seed, phase = sample["seed"], sample["phase"]
                if phase in groups[seed]:
                    raise ValueError("Duplicate baseline sample")
                groups[seed][phase] = sample["sha256"]
        if not groups or any(set(v) != {"trace","repeat"} or v["trace"] != v["repeat"]
                             for v in groups.values()):
            raise ValueError("Missing or unstable baseline in follow-up comparison")
        return groups
    if old.get("digest_version", 1) != new.get("digest_version", 1):
        # Only unmodified v1 bytes can be compared across the boundary.
        if "digest_version" in old or any(s["numpy_chars"] for s in new["samples"]):
            raise ValueError("Incompatible digest versions. Collect a fresh baseline suite")
    if signatures(old) != signatures(new):
        raise ValueError("Follow-up baseline digests or seeds differ. Keep separate reports")


def apply_followups(cases, updates):
    """Supersede a baseline-only case with explicit consent and retain its source key."""
    names = defaultdict(list)
    for key,row in cases.items():
        if row["status"] == "baseline_only":
            names[row["case"]].append(key)
    replaced = {}
    for key,row in updates.items():
        choices = names.pop(row["case"], [])
        if len(choices) != 1 or key in cases:
            raise ValueError("Follow-up requires one unique baseline-only predecessor: "+key)
        old = choices[0]
        same_baseline(cases[old],row)
        replaced[key] = old
        del cases[old]
        cases[key] = row
    return replaced


def metrics(cases, functions):
    status = Counter(r["status"] for r in cases.values())
    n_pair = sum(status[k] for k in PAIRED)
    categories = defaultdict(Counter)
    for x in functions.values():
        c = categories[x["category"]]
        c["indexed"] += 1
        c["observed"] += bool(x["hit"])
        c["verified"] += bool(x["verified"])
        c["in_paired_case"] += bool(x["in_paired_case"])
    return dict(categories=dict(categories), never_observed=sum(not x["hit"] for x in functions.values()),
                observed_without_pass=sum(bool(x["hit"]) and not x["verified"] for x in functions.values()),
                baseline_only=status["baseline_only"],
                candidate_attempted=sum(any(s["variant"] == "candidate" for s in r["samples"])
                                        or r["status"] == "candidate_error" for r in cases.values()),
                candidate_mismatch=status["mismatch"], candidate_error=status["candidate_error"],
                baseline_error=status["baseline_error"], unstable=status["unstable"],
                blocked=status["blocked"], untraced=status["untraced"], paired_exact=n_pair,
                exact_pairs=sum(len(r["pairs"]) for r in cases.values() if r["status"] in PAIRED),
                screen_gain=status["screen_gain"], no_clear_gain=status["no_clear_gain"])


def make_plan(report):
    """Queue each uncovered definition or argument, and each case requiring a decision."""
    functions = report["functions"]
    rows = []
    for key in report["gaps"]:
        f = functions[key]
        category = f['category']
        if f["verified"]:
            action = "exercise_missing_mode"
        elif f["hit"]:
            action = "review_failed_path"
        elif category in {"stub", "signature", "earlier_definition"}:
            action = "review_definition"
        elif category == "script_only":
            action = "review_script_inputs"
        elif category == "public_name":
            action = "build_fixture"
        else:
            action = "exercise_via_caller"
        rows.append(dict(key=key, name=f["name"], category=category, parameters=f["parameters"],
                         caller_examples=f["callers"][:5], action=action,
                         mentions=f["mentions"], missing=f["unseen_arguments"]))
    actions = {"baseline_only":"review_for_optimization", "baseline_error":"repair_or_document_baseline",
               "blocked":"resolve_dependency_or_scope", "unstable":"stabilize_baseline",
               "mismatch":"reject_and_diagnose", "candidate_error":"repair_candidate",
               "untraced":"check_source_path", "no_clear_gain":"profile_or_revert",
               "screen_gain":"independent_ao_review"}
    case_rows = [dict(case=k, action=actions[r["status"]], status=r["status"], features=r["features"],
                      reason=r.get("error") or r.get("reason",""), candidate=r.get("candidate",""))
                 for k,r in report["cases"].items()]
    return dict(counts=report["counts"], definitions=rows, cases=case_rows, pending=report["pending"],
                scope=report["scope"])

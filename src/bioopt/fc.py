"""Feature coverage and exact-output screening for trusted synthetic workloads."""
import argparse
import ast
from collections import Counter, defaultdict
import hashlib
import json
import os
from pathlib import Path
import re
import sys

from .execution import capture_environment, run_command
from .fc_worker import save
from .fc_inventory import apply_followups, catalog, metrics, make_plan, trace_report, validate_pass

ROOT = Path(__file__).resolve().parent
WORKER = ROOT / "fc_worker.py"
PASS = {"baseline_only", "screen_gain", "no_clear_gain"}
PARAMS = {"mode", "cv_mode", "syn_mode", "operation", "layer_key", "model"}


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def candidate_files(root, audited):
    for file, info in audited["files"].items():
        p = root / file
        if info["status"] in {"symlink", "excluded", "special"}:
            continue
        if p.suffix.lower() in (".rst", ".md", ".ipynb", ".py", ".pyw", ".pyi"):
            yield file, p


def discover(source, packages, out):
    if (ROOT/"optimizer/audit.py").is_file():
        from .optimizer import audit
    else:
        import audit
    if out.is_relative_to(source) or not source.is_dir():
        raise ValueError("Choose a directory to scan and a new output outside it")
    audited = audit.inventory(source)
    prefixes = []
    for package in packages:
        p = Path(package)
        if p.is_absolute() or ".." in p.parts or not (source/p).is_dir():
            raise ValueError("Package paths must be relative directories inside the source")
        prefixes.append(p)
    selected = {k: {f:u[f] for f in ("file","name","start","end","kind","callers","hints")}
                for k,u in audited["units"].items() if u["kind"] in {"def","async"}
                and any(Path(u["file"]).is_relative_to(p) for p in prefixes)}
    if not selected:
        raise ValueError("No Python functions indexed for the selected packages")
    by_name = defaultdict(list)
    for key, item in selected.items():
        by_name[item["name"].split(".")[-1]].append(key)
        item["mentions"] = []
    unresolved, hashes, sources = [], {}, []
    for file, p in candidate_files(source, audited):
        raw = p.read_bytes()
        hashes[file] = hashlib.sha256(raw).hexdigest()
        if any(Path(file).is_relative_to(prefix) for prefix in prefixes) and p.suffix==".py":
            continue
        suffix = p.suffix.lower()
        kind = ("notebook" if suffix==".ipynb" else "test" if "test" in file.lower() else
                "docs" if suffix in {".rst",".md"} else "script")
        sources.append(dict(file=file, kind=kind))
        calls = []
        try:
            if suffix in {".md",".rst"}:
                code = raw.decode("utf8")
                for n, line in enumerate(code.splitlines(),1):
                    for name in re.findall(r"\b([a-zA-Z_]\w*)\s*\(", line):
                        if name in by_name:
                            calls.append((name,n,{}))
            else:
                code,_ = audit.source(raw,suffix)
                for node in ast.walk(ast.parse(code)):
                    if isinstance(node,ast.Call):
                        expr = audit.dotted(node.func)
                        name = expr.rsplit(".",1)[-1]
                        if name in by_name:
                            modes = {k.arg:k.value.value for k in node.keywords
                                     if k.arg in PARAMS and isinstance(k.value,ast.Constant)
                                     and isinstance(k.value.value,str)}
                            calls.append((name,node.lineno,modes))
                        elif expr.startswith(tuple(p.name+"." for p in prefixes)+("tg.","grn.")):
                            unresolved.append(dict(file=file,line=node.lineno,expr=expr))
        except (SyntaxError, LookupError, UnicodeError, TypeError, ValueError, KeyError, AttributeError) as exc:
            unresolved.append(dict(file=file, error=str(exc)))
        for name,line,modes in calls:
            for k in by_name[name]:
                selected[k]["mentions"].append(dict(file=file, line=line, kind=kind, modes=modes,
                                                      ambiguous=len(by_name[name])>1))
    api = catalog(source,selected)
    data = dict(schema=2, source=str(source), packages=packages, functions=selected, api=api,
                hashes=hashes, unresolved=unresolved, documents=sources)
    out.mkdir(parents=True, exist_ok=False)
    save(out/"inventory.json", data)
    save(out/"au.json", audited)
    return dict(functions=len(selected), categories=dict(Counter(x["category"] for x in api.values())),
                mentioned=sum(bool(f["mentions"]) for f in selected.values()),
                sources=dict(Counter(d["kind"] for d in sources)), unresolved=len(unresolved),
                inventory=str(out/"inventory.json"))


def receipts(inv, folders):
    cases, pending = {}, []
    for folder in folders:
        if (folder/"invalid.json").exists():
            raise ValueError("Changed inputs invalidate suite "+str(folder))
        manifest = read(folder/"manifest.json")
        if any(manifest[k] != inv[k] for k in ("hashes", "packages", "functions")):
            raise ValueError("Do not combine receipts from different inventories")
        label = folder.name
        for k,meta in read(folder/"registry.json").items():
            name = label+"/"+k
            if name in cases or name in pending:
                raise ValueError("Use distinct suite directory names")
            p = folder/"cases"/(k+".json")
            if p.is_file():
                row = read(p)
                if row["case"] != k:
                    raise ValueError("Receipt ID differs from registry: "+name)
                validate_pass(row, manifest, meta)
                reason = meta.get("reason") or meta.get("baseline_only_reason") or meta.get("baseline_reason")
                if reason:
                    row["reason"] = reason
                cases[name] = row
            else:
                pending.append(name)
    return cases, pending


def summary(inv, folders, followups=()):
    cases, pending = receipts(inv,folders)
    replaced, previous = {}, {}
    for folder in followups:
        updates, incomplete = receipts(inv,[folder])
        if incomplete:
            raise ValueError("Follow-up suites must be complete. Pending: "+", ".join(incomplete))
        if set(updates).intersection(set(previous) | set(pending)):
            raise ValueError("Use distinct follow-up suite directory names")
        before = dict(cases)
        step = apply_followups(cases,updates)
        previous.update({old:before[old] for old in step.values()})
        replaced.update(step)
    hits, passed, screened, modes = defaultdict(list), defaultdict(list), defaultdict(list), defaultdict(set)
    for name, row in cases.items():
        for key in row["observed"]:
            hits[key].append(name)
            if row["status"] in PASS:
                passed[key].append(name)
            if row["status"] in {"screen_gain","no_clear_gain"}:
                screened[key].append(name)
        if row["status"] in PASS:
            for key,values in row["modes"].items():
                modes[key].update(values)
    for old,row in previous.items():
        # Keep original A/A evidence if a follow-up loses a path or fails.
        for key in row["observed"]:
            if not passed.get(key):
                passed[key].append(old)
            if not hits.get(key):
                hits[key].append(old)
        for key,values in row["modes"].items():
            modes[key].update(values)
    todo, functions = [], {}
    for key, info in inv["functions"].items():
        missing = [dict(name=k, value=v, file=m["file"], line=m["line"])
                   for m in info["mentions"] if not m["ambiguous"]
                   for k,v in m["modes"].items() if v not in modes[key+"."+k]]
        api = inv.get("api",{}).get(key,dict(category="manual",parameters=None,owner=None))
        functions[key] = dict(**api, callers=info["callers"], name=info["name"], hit=hits.get(key,[]), verified=passed.get(key,[]),
                              in_paired_case=screened.get(key,[]), mentions=info["mentions"],
                              unseen_arguments=missing)
        if not passed.get(key) or missing:
            todo.append(key)
    todo.sort(key=lambda k: (-bool(functions[k]["mentions"]), -len(inv["functions"][k]["callers"]), k))
    counts = dict(indexed=len(functions), observed=len(hits), verified=len(passed),
                  in_paired_case=len(screened), cases=len(cases), pending=len(pending),
                  statuses=dict(Counter(x["status"] for x in cases.values())))
    counts.update(metrics(cases,functions))
    return dict(schema=2, counts=counts, cases=cases, pending=pending, functions=functions, gaps=todo,
                replaced=replaced, prior_cases=previous, trace_comparison=trace_report(cases,functions),
                observed_modes={k: sorted(v) for k,v in modes.items() if v},
                scope="Only traced parent Python calls. A case verifies its returned outputs. "
                      "A paired path does not establish speedup or correctness of each subroutine.")


def freeze(inv, args):
    adapter = args.adapter.resolve(strict=True)
    root = Path(inv["source"])
    for file, expected in inv["hashes"].items():
        if sha(root/file) != expected:
            raise ValueError("Scanned source changed: "+file)
    environment = capture_environment(args.threads)
    return dict(source=str(root), hashes=inv["hashes"], packages=inv["packages"],
                trace_version=2, digest_version=2, worker_hashseed="42",
                runner=sha(WORKER), adapter=str(adapter), adapter_hash=sha(adapter),
                dependencies={str(p.resolve()):sha(p) for p in args.pin},
                python=str(args.python.absolute()), environment=environment, seeds=args.seed or [42,113],
                pairs=args.pairs, cases=args.case, functions=inv["functions"])


def execute(inv, args):
    folder = args.out.resolve()
    if folder.is_relative_to(Path(inv["source"])):
        raise ValueError("Output must be outside the source tree")
    if args.pairs<2 or args.pairs%2 or args.timeout<=0 or len(set(args.seed))!=len(args.seed):
        raise ValueError("Require positive timeout, unique seeds and an even number of pairs >= 2")
    spec = freeze(inv,args)
    if args.resume:
        if read(folder/"manifest.json") != spec or (folder/"invalid.json").exists():
            raise ValueError("Source, adapter, seeds, allocation or runner changed. Start a fresh suite")
    else:
        folder.mkdir(mode=0o700,parents=True)
        (folder/"cases").mkdir()
        save(folder/"manifest.json",spec)
    name = "attempt-%04d" % (len(list(folder.glob("attempt-*.json")))+1)
    job = folder/(name+".json")
    save(job,spec)
    env = {**os.environ, **spec["environment"]["threads"], "PYTHONHASHSEED":spec["worker_hashseed"],
           "PYTHONDONTWRITEBYTECODE":"1","PYTHONNOUSERSITE":"1","PYTHONOPTIMIZE":"0"}
    result = run_command([spec["python"],str(WORKER),str(job)],folder/(name+".log"),folder,
                         env,args.timeout,monitor=not args.no_monitor)
    save(folder/("run-"+name+".json"),result)
    try:
        if freeze(inv,args) != spec:
            raise ValueError("Inputs changed during measurement")
    except (ValueError, OSError):
        save(folder/"invalid.json",{"reason":"input changed"})
        raise
    if result["status"]!=0:
        raise ValueError("Worker stopped (%s), see %s.log. Resume preserves finished cases." %
                         (result["status"],folder/name))
    report = summary(inv,[folder])
    save(folder/"summary.json",report)
    return report["counts"]


def main(argv=None):
    parser = argparse.ArgumentParser(prog="bioopt fc",description=__doc__)
    subs = parser.add_subparsers(dest="action",required=True)
    compose = subs.add_parser("compose", help="Check a trusted two-change adapter for combination and recovery errors")
    compose.add_argument("--adapter", type=Path, required=True)
    compose.add_argument("--out", type=Path, required=True)
    compose.add_argument("--python", type=Path, default=Path(sys.executable))
    compose.add_argument("--seed", type=int, action="append", default=[])
    compose.add_argument("--pin", type=Path, action="append", default=[])
    compose.add_argument("--timeout", type=int, default=120, help="Seconds per fresh worker")
    scan = subs.add_parser("scan",help="Index Python functions and tutorial references without imports")
    scan.add_argument("source",type=Path)
    scan.add_argument("--package",action="append",required=True,help="Relative code directory. Repeatable.")
    run = subs.add_parser("run",help="Run a trusted adapter with Watcher and exact output checks")
    run.add_argument("--adapter",type=Path,required=True)
    run.add_argument("--python",type=Path,default=Path(sys.executable))
    run.add_argument("--pin",type=Path,action="append",default=[])
    run.add_argument("--case",action="append",default=[])
    run.add_argument("--seed",type=int,action="append",default=[])
    run.add_argument("--pairs",type=int,default=2)
    run.add_argument("--threads",type=int,default=1)
    run.add_argument("--timeout",type=int,default=600)
    run.add_argument("--no-monitor",action="store_true")
    run.add_argument("--resume",action="store_true")
    run.add_argument("--strict",action="store_true",help="Return 1 on failed or blocked selected cases")
    report = subs.add_parser("report",help="Combine execution evidence and list uncovered functions")
    plan = subs.add_parser("plan",help="Prioritize fixtures and case-specific AO follow-up actions")
    for cmd in (plan,report):
        cmd.add_argument("runs",type=Path,nargs="*" if cmd==plan else "+")
        cmd.add_argument("--followup",type=Path,action="append",default=[],
                         help="Revisit baseline-only cases. Require matching IDs, seeds and A/A digests.")
    for cmd in (scan,run,report,plan):
        cmd.add_argument("--out",type=Path,required=True)
        if cmd!=scan:
            cmd.add_argument("--scan",type=Path,required=True)
    args = parser.parse_args(argv)
    try:
        if args.action=="compose":
            from .fc_compose import check
            result = check(args)
            print(json.dumps(result, ensure_ascii=False))
            return 0 if result["status"]=="verified_for_cases" else 1
        if args.action=="scan":
            result = discover(args.source.resolve(),args.package,args.out.resolve())
        else:
            inv = read(args.scan/"inventory.json")
            if args.action=="run":
                result = execute(inv,args)
            else:
                data = summary(inv,[x.resolve() for x in args.runs],[x.resolve() for x in args.followup])
                if args.action == "plan":
                    data = make_plan(data)
                with args.out.open("x",encoding="utf8") as stream:
                    json.dump(data,stream,indent=2,ensure_ascii=False)
                result = data["counts"]
    except (OSError,KeyError,ValueError,TypeError) as e:
        parser.error(str(e))
    print(json.dumps(result,ensure_ascii=False))
    if getattr(args,"strict",False) and set(result["statuses"]) - PASS:
        return 1
    return 0


if __name__=="__main__":
    sys.exit(main())

"""Qualify a trusted baseline, then hand observed stages and source to the host agent."""
from dataclasses import replace
import json
from pathlib import Path
import subprocess
import sys

if __package__:
    from .archive import save
    from .diagnose import diagnose
    from .retrieve import library, search
else:
    from archive import save
    from diagnose import diagnose
    from retrieve import library, search


def start(args):
    from bioopt.benchmark import run_benchmark
    from bioopt.contracts import load_spec
    work = args.workdir.resolve(strict=True)
    source = (args.source or work).resolve(strict=True)
    out = args.out.resolve()
    if not source.is_dir() or out.is_relative_to(source):
        raise ValueError("Use a source directory and a new evidence directory outside that source")
    task = json.loads(args.task.read_text(encoding="utf8"))
    out.mkdir(parents=True, exist_ok=False, mode=0o700)
    # Run two independent copies of the unchanged entry with separate output directories.
    ref = out / "repeat.json"
    save(ref, dict(schema_version="1.0", case_id=task["case_id"], candidate_id="reference-repeat",
                   revision=task["baseline_revision"], candidate=task["baseline"]))
    spec = load_spec(args.task, ref)
    spec = replace(spec, warmups=0, repeats=1, minimum_paired_speedup=None)
    (out / "task.json").write_bytes(args.task.read_bytes())
    receipt = run_benchmark(spec, out/"baseline", work)
    result = dict(status=receipt["status"], task_sha256=dict(spec.manifest_sha256)["task"],
                  receipt=str(out/"baseline/receipt.json"), comparison="reference-repeat",
                  qualification="Repeatability under the supplied verifier only", auto_accept=False)
    if receipt["status"] != "pass":
        result["next"] = "repair_or_check_baseline"
        save(out/"handoff.json", result)
        return result
    review = subprocess.run([sys.executable, str(Path(__file__).with_name("audit.py")), "scan",
                             str(source), str(out/"au")], capture_output=True, text=True, check=False)
    if review.returncode:
        raise ValueError("AU scan failed: " + review.stderr.strip())
    result["au"] = json.loads(review.stdout)
    summary = receipt["pairs"][0]["runs"]["baseline"].get("resources", {}).get("summary")
    if summary:
        obs = diagnose(json.loads(Path(summary).read_text(encoding="utf8")))
        save(out/"diagnosis.json", obs)
        result["watch"] = summary
        result["watch_flags"] = obs["flags"]
        result["diagnosis"] = str(out/"diagnosis.json")
        stages = " ".join(s["name"] for s in obs["stages"] if s["usable"])
    else:
        result.update(watch=None, watch_flags=["watch_unavailable"])
        stages = ""
    hits = search(library(), " ".join([task["case_id"], stages, args.query]))
    save(out/"retrieval.json", hits)
    result["retrieved"] = [h["id"] for h in hits["leads"]]
    result["next"] = "review_baseline_semantics_and_fill_au" if summary else "collect_longer_watch_before_ranking"
    save(out/"handoff.json", result)
    return result


def initialize(args):
    """Prepare a byte-exact single-file contract without executing the target."""
    from bioopt.benchmark import _file_digest
    from bioopt.execution import capture_environment
    cmd = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not cmd or not any("{output}" in word for word in cmd):
        raise ValueError("Pass the reference command after -- with {output} in its destination")
    if not args.case.strip() or not args.revision.strip():
        raise ValueError("Specify the case and baseline revision")
    result = Path(args.result)
    if result.is_absolute() or ".." in result.parts or not result.name or "{" in str(result):
        raise ValueError("Provide a relative file name under {output}")
    capture_environment(args.threads)
    work = args.workdir.resolve(strict=True)
    pins = {name: _file_digest(work/name) for name in args.input}
    task = dict(schema_version="1.0", case_id=args.case, baseline_revision=args.revision,
                claim_scope="Fresh process including output writing", input_sha256=pins,
                equivalence_contract=f"Identical bytes in {result}", baseline=cmd,
                validate=["cmp", "{baseline}/"+str(result), "{candidate}/"+str(result)],
                threads=args.threads, timeout_seconds=args.timeout, warmups=0, repeats=args.repeats)
    save(args.out, task)
    return dict(task=str(args.out), executed=False, next="review_contract_then_start")

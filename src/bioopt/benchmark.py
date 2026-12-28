"""Run paired commands and retain a receipt for each independently validated run."""
import hashlib
import json
import os
from pathlib import Path
import re
import statistics

from .contracts import BenchmarkSpec, COMMAND_KEYS
from .execution import capture_environment, run_command


IMPLEMENTATIONS = ("baseline", "candidate")
PLACEHOLDER = re.compile(r"\{(baseline|candidate|output|pair)\}")


def _file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _input_digests(spec: BenchmarkSpec, workdir: Path) -> dict:
    result = {}
    for path, expected in spec.inputs:
        source = workdir / path
        if not source.is_file():
            raise ValueError(f"input must be a regular file: {source}")
        actual = _file_digest(source)
        if expected is not None and actual != expected:
            raise ValueError(f"input SHA-256 mismatch: {source}")
        result[path] = actual
    return result


def _expand(argv, values):
    return [PLACEHOLDER.sub(lambda match: str(values[match[1]]), arg) for arg in argv]


def _save(report, path):
    sibling = path.with_suffix(".tmp")
    sibling.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    sibling.replace(path)


def _summarize(pairs):
    measured = [pair["runs"] for pair in pairs if not pair["warmup"]]
    summary = {}
    for label in IMPLEMENTATIONS:
        times = [row[label]["elapsed_seconds"] for row in measured]
        summary[label] = {
            "median_seconds": statistics.median(times),
            "range_seconds": [min(times), max(times)],
            "max_observed_rss_kib": max(row[label]["peak_rss_kib"] for row in measured),
        }
    summary["median_paired_speedup"] = statistics.median(
        row["baseline"]["elapsed_seconds"] / row["candidate"]["elapsed_seconds"]
        for row in measured
    )
    return summary


def run_benchmark(spec: BenchmarkSpec, out: Path, workdir: Path, *, monitor: bool = True) -> dict:
    """Execute a trusted task in a fresh output directory and return its receipt."""
    out = out.resolve()
    workdir = workdir.resolve(strict=True)
    if not workdir.is_dir():
        raise ValueError(f"workdir must be a directory: {workdir}")
    environment = capture_environment(spec.threads)
    input_digests = _input_digests(spec, workdir)
    env = {**os.environ, **environment["threads"]}
    out.mkdir(parents=True, exist_ok=False)
    receipt_path = out / "receipt.json"
    receipt = {
        "schema_version": "1.0" if spec.candidate_id is None else "2.0",
        "case_id": spec.case_id,
        "claim_scope": spec.claim_scope,
        "contract": spec.equivalence_contract,
        "input_sha256": input_digests,
        "manifest_sha256": dict(spec.manifest_sha256),
        "baseline_revision": spec.baseline_revision,
        "candidate_id": spec.candidate_id,
        "candidate_revision": spec.candidate_revision,
        "workdir": str(workdir),
        "environment": environment,
        "commands": spec.commands,
        "timeout_seconds": spec.timeout_seconds,
        "warmups": spec.warmups,
        "repeats": spec.repeats,
        "minimum_paired_speedup": spec.minimum_paired_speedup,
        "pairs": [],
        "status": "incomplete",
    }
    _save(receipt, receipt_path)

    try:
        for index in range(spec.warmups + spec.repeats):
            folder = out / f"pair_{index:03d}"
            paths = {label: folder / label for label in IMPLEMENTATIONS}
            for path in paths.values():
                path.mkdir(parents=True)
            order = IMPLEMENTATIONS if index % 2 == 0 else IMPLEMENTATIONS[::-1]
            pair = {"warmup": index < spec.warmups, "order": list(order), "runs": {}}
            receipt["pairs"].append(pair)
            for label in (*order, COMMAND_KEYS[2]):
                values = {**paths, "pair": index, "output": paths.get(label, folder)}
                cmd = _expand(spec.commands[label], values)
                scratch = folder / f"{label}_tmp"
                scratch.mkdir()
                pair["runs"][label] = {"status": "running", "argv": cmd}
                _save(receipt, receipt_path)
                raw = run_command(cmd, folder / f"{label}.log", workdir, {**env, "TMPDIR": str(scratch)},
                                  spec.timeout_seconds, monitor=monitor and label in IMPLEMENTATIONS)
                pair["runs"][label].update(raw)
                if raw["status"] != 0:
                    receipt["status"] = "validation_failed" if label == "validate" else "run_failed"
                    _save(receipt, receipt_path)
                    return receipt
                _save(receipt, receipt_path)
            if monitor:
                try:
                    from .watch_report import save_pair
                    save_pair(pair, folder)
                except Exception as exc:
                    pair["resource_comparison_error"] = str(exc)
                _save(receipt, receipt_path)

        if spec.candidate_id is not None:
            try:
                if _input_digests(spec, workdir) != input_digests:
                    raise ValueError("recorded inputs changed during the comparison")
            except (OSError, ValueError) as exc:
                receipt.update(status="input_changed", error=str(exc))
                _save(receipt, receipt_path)
                return receipt
        receipt["summary"] = _summarize(receipt["pairs"])
        speedup = receipt["summary"]["median_paired_speedup"]
        goal = spec.minimum_paired_speedup
        receipt["status"] = "performance_failed" if goal is not None and speedup < goal else "pass"
    except KeyboardInterrupt:
        receipt["status"] = "interrupted"
        _save(receipt, receipt_path)
        raise
    except OSError as exc:
        receipt.update(status="runner_error", error=str(exc))
        _save(receipt, receipt_path)
        raise

    _save(receipt, receipt_path)
    return receipt

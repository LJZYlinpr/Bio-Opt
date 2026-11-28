"""Load a frozen benchmark task and an independently supplied candidate."""
from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import re


COMMAND_KEYS = ("baseline", "candidate", "validate")
TASK_KEYS = {
    "schema_version", "case_id", "baseline_revision", "claim_scope", "equivalence_contract",
    "baseline", "validate", "input_sha256", "threads", "timeout_seconds", "warmups", "repeats",
    "minimum_paired_speedup",
}
CANDIDATE_KEYS = {"schema_version", "case_id", "candidate_id", "revision", "candidate"}


@dataclass(frozen=True)
class BenchmarkSpec:
    case_id: str
    claim_scope: str
    equivalence_contract: str
    baseline: tuple[str, ...]
    candidate: tuple[str, ...]
    validate: tuple[str, ...]
    inputs: tuple[tuple[str, str | None], ...]
    threads: int | None
    timeout_seconds: int
    warmups: int
    repeats: int
    minimum_paired_speedup: float | None
    baseline_revision: str | None
    candidate_id: str | None
    candidate_revision: str | None
    manifest_sha256: tuple[tuple[str, str], ...]

    @property
    def commands(self) -> dict[str, tuple[str, ...]]:
        return {key: getattr(self, key) for key in COMMAND_KEYS}


def _unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _document(path):
    data = path.read_bytes()
    spec = json.loads(data, object_pairs_hook=_unique_keys)
    if not isinstance(spec, dict):
        raise ValueError(f"expected a JSON object in {path}")
    return spec, hashlib.sha256(data).hexdigest()


def _text(spec, key):
    value = spec.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{key} must be a nonempty string")
    return value


def _argv(spec, key):
    value = spec.get(key)
    if (not isinstance(value, list) or not value or not value[0]
            or any(not isinstance(arg, str) or "\0" in arg for arg in value)):
        raise ValueError(f"{key} must be a nonempty argv array of strings")
    return tuple(value)


def _integer(spec, key, default, minimum, legacy):
    value = spec.get(key, default)
    if legacy:
        value = int(value)
    if type(value) is not int or value < minimum:
        raise ValueError(f"{key} must be an integer >= {minimum}")
    return value


def _input_pins(spec, legacy):
    if legacy:
        inputs = spec.get("inputs", [])
        if not isinstance(inputs, list) or not all(isinstance(path, str) and path for path in inputs):
            raise ValueError("inputs must be a list of file paths")
        return tuple((path, None) for path in inputs)
    pins = spec.get("input_sha256")
    if not isinstance(pins, dict):
        raise ValueError("input_sha256 must map file paths to SHA-256 digests")
    for path, digest in pins.items():
        if not path or "\0" in path or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ValueError(f"invalid file path or SHA-256 digest: {path!r}")
    return tuple(pins.items())


def _reject_unknown(spec, fields, name):
    unknown = spec.keys() - fields
    if unknown:
        raise ValueError(f"unsupported {name} fields: {', '.join(sorted(unknown))}")


def load_spec(task_path: Path, candidate_path: Path | None = None) -> BenchmarkSpec:
    """Accept the original combined manifest as well as the versioned split format."""
    task, task_hash = _document(task_path)
    legacy = candidate_path is None
    goal = None
    if legacy:
        if "schema_version" in task and "candidate" not in task:
            raise ValueError("versioned tasks require a separate --candidate manifest")
        candidate = task
        hashes = (("combined", task_hash),)
    else:
        candidate, candidate_hash = _document(candidate_path)
        if task.get("schema_version") != "1.0" or candidate.get("schema_version") != "1.0":
            raise ValueError("task and candidate must both declare schema_version '1.0'")
        _reject_unknown(task, TASK_KEYS, "task")
        _reject_unknown(candidate, CANDIDATE_KEYS, "candidate")
        if _text(candidate, "case_id") != _text(task, "case_id"):
            raise ValueError("candidate case_id does not match task case_id")
        hashes = (("task", task_hash), ("candidate", candidate_hash))
        if "minimum_paired_speedup" in task:
            goal = task["minimum_paired_speedup"]
            if type(goal) not in (int, float) or not math.isfinite(goal) or goal <= 0:
                raise ValueError("minimum_paired_speedup must be finite and positive")

    return BenchmarkSpec(
        case_id=_text(task, "case_id"),
        claim_scope=_text(task, "claim_scope"),
        equivalence_contract=_text(task, "equivalence_contract"),
        baseline=_argv(task, "baseline"),
        candidate=_argv(candidate, "candidate"),
        validate=_argv(task, "validate"),
        inputs=_input_pins(task, legacy),
        threads=None if legacy and "threads" not in task else _integer(task, "threads", None, 1, legacy),
        timeout_seconds=_integer(task, "timeout_seconds", 300, 1, legacy),
        warmups=_integer(task, "warmups", 1, 0, legacy),
        repeats=_integer(task, "repeats", 5, 1, legacy),
        minimum_paired_speedup=goal,
        baseline_revision=None if legacy else _text(task, "baseline_revision"),
        candidate_id=None if legacy else _text(candidate, "candidate_id"),
        candidate_revision=None if legacy else _text(candidate, "revision"),
        manifest_sha256=hashes,
    )

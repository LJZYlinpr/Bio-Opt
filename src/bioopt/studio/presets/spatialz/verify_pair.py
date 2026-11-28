"""Compare baseline and candidate SpatialZ arrays using exact NumPy equality."""

import argparse
import json
from pathlib import Path

import numpy as np


FIELDS = ("expression", "coordinates", "labels", "cell_names", "gene_names")


def load(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"expected a regular SpatialZ result archive: {path}")
    with np.load(path, allow_pickle=False) as archive:
        missing = [field for field in FIELDS if field not in archive]
        if missing:
            raise ValueError(f"{path} is missing fields: {missing}")
        return {field: np.array(archive[field], copy=True) for field in FIELDS}


def compare(baseline_path, candidate_path):
    baseline = load(baseline_path)
    candidate = load(candidate_path)
    fields = {}
    equivalent = True
    for name in FIELDS:
        left, right = baseline[name], candidate[name]
        same = left.shape == right.shape and left.dtype == right.dtype and np.array_equal(left, right)
        fields[name] = {
            "exact": bool(same),
            "baseline_shape": list(left.shape),
            "candidate_shape": list(right.shape),
            "baseline_dtype": str(left.dtype),
            "candidate_dtype": str(right.dtype),
        }
        if left.shape == right.shape and left.dtype == right.dtype and left.dtype.kind in "fiu":
            fields[name]["different_elements"] = int(np.count_nonzero(left != right))
        equivalent &= same
    return {"equivalent": bool(equivalent), "fields": fields}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    args = parser.parse_args()
    baseline = args.baseline / "result.npz" if args.baseline.is_dir() else args.baseline
    candidate = args.candidate / "result.npz" if args.candidate.is_dir() else args.candidate
    result = compare(baseline, candidate)
    print(json.dumps(result, sort_keys=True), flush=True)
    if not result["equivalent"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()

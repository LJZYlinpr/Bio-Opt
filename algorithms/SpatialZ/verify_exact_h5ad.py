"""Compare every stored H5AD dataset and attribute with bounded read buffers."""

import argparse
import json
from pathlib import Path

import h5py
import numpy as np


def exact(left, right):
    a, b = np.asarray(left), np.asarray(right)
    if a.shape != b.shape or a.dtype != b.dtype:
        return False
    if a.dtype.kind in "fc":
        return np.array_equal(np.ascontiguousarray(a).view(np.uint8),
                              np.ascontiguousarray(b).view(np.uint8))
    return np.array_equal(a, b)


def inspect(left, right, counts):
    if left.attrs.keys() != right.attrs.keys():
        raise ValueError(f"{left.name}: attribute names differ")
    for key in left.attrs:
        if not exact(left.attrs[key], right.attrs[key]):
            raise ValueError(f"{left.name}: attribute {key} differs")
        counts["attributes"] += 1
    if isinstance(left, h5py.Group) and isinstance(right, h5py.Group):
        if left.keys() != right.keys():
            difference = sorted(set(left.keys()) ^ set(right.keys()))
            raise ValueError(f"{left.name}: different children {difference}")
        for key in left:
            inspect(left[key], right[key], counts)
        return
    if not (isinstance(left, h5py.Dataset) and isinstance(right, h5py.Dataset)):
        raise ValueError(f"{left.name}: stored object types differ")
    if (left.shape != right.shape or left.dtype != right.dtype
            or left.dtype.metadata != right.dtype.metadata):
        raise ValueError(f"{left.name}: dataset shape or dtype differs")
    counts["datasets"] += 1
    counts["values"] += left.size
    if not left.ndim:
        if not exact(left[()], right[()]):
            raise ValueError(f"{left.name}: scalar values differ")
        return
    row_bytes = max(1, int(np.prod(left.shape[1:])) * left.dtype.itemsize)
    step = max(1, min(8192, 8 * 1024**2 // row_bytes))
    for start in range(0, left.shape[0], step):
        stop = min(start + step, left.shape[0])
        if not exact(left[start:stop], right[start:stop]):
            raise ValueError(f"{left.name}: values differ in rows {start}:{stop}")


def compare_file(left, right):
    counts = {"datasets": 0, "attributes": 0, "values": 0}
    with h5py.File(left, "r") as baseline, h5py.File(right, "r") as candidate:
        inspect(baseline, candidate, counts)
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    args = parser.parse_args()
    if args.baseline.is_dir() and args.candidate.is_dir():
        files = {path.name for path in args.baseline.glob("*.h5ad")}
        if not files or files != {path.name for path in args.candidate.glob("*.h5ad")}:
            parser.error("the baseline and candidate must contain the same nonempty H5AD set")
        pairs = [(args.baseline / name, args.candidate / name) for name in sorted(files)]
    else:
        pairs = [(args.baseline, args.candidate)]
    records = []
    for baseline, candidate in pairs:
        try:
            counts = compare_file(baseline, candidate)
            records.append(dict(file=baseline.name, exact=True, **counts))
        except (ValueError, OSError) as exc:
            records.append(dict(file=baseline.name, exact=False, error=str(exc)))
    passed = all(record["exact"] for record in records)
    print(json.dumps(dict(exact=passed, files=records), indent=2))
    if not passed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()

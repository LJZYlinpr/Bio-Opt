"""Run the original and optimized SpatialZ functions on the same frozen ABCA-1 anchors."""

import argparse
import json
import os
from pathlib import Path
import sys
from time import monotonic, sleep
from types import SimpleNamespace

import anndata as ad
import numpy as np
from ot.backend import TorchBackend
import torch


ROOT = Path(os.environ["SPATIALZ_REFERENCE"])
SOURCE = ROOT
sys.path.insert(0, str(SOURCE / "src"))
from run_abca_window import PARAMETERS, exact_sampling, write_layer


class CapturedCoordinates(Exception):
    pass


def deterministic_uniform_ot(point_counts, projections):
    # POT uses a constant 1 / n mass for every point. Freeze the existing
    # CUDA prefix sums before enabling deterministic gather backward.
    scans = {}
    for count in set(point_counts):
        weights = torch.full((count, projections), 1 / count, device="cuda", dtype=torch.float32)
        scan = TorchBackend.cumsum(None, weights, 0)
        assert torch.equal(scan, TorchBackend.cumsum(None, weights, 0))
        scans[tuple(weights.shape)] = scan

    def fixed_cumsum(self, weights, axis=None):
        if axis != 0 or weights.requires_grad or weights.dtype != torch.float32:
            raise RuntimeError("Only the pinned, uniform-mass OT scan is supported")
        return scans[tuple(weights.shape)]

    TorchBackend.cumsum = fixed_cumsum
    torch.use_deterministic_algorithms(True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("original", "optimized", "probe"))
    parser.add_argument("layer")
    parser.add_argument("output", type=Path)
    parser.add_argument("--legacy", action="store_true")
    parser.add_argument("--gpu-ready-marker", type=Path)
    parser.add_argument("--mender-workers", type=int)
    args = parser.parse_args()

    if args.mode == "optimized":
        exact_sampling.configure_mender(args.mender_workers or 3)
        native = exact_sampling._native
    else:
        native = exact_sampling.load_native()
        if args.mender_workers is not None:
            exact_sampling.CappedMender.workers = args.mender_workers
            native.MENDER = SimpleNamespace(MENDER=exact_sampling.CappedMender)
        if args.mode == "probe":
            class CaptureNeighbors:
                def __init__(self, **kwargs):
                    pass

                def fit(self, coordinates):
                    return self

                def kneighbors(self, coordinates):
                    np.save(args.output, coordinates)
                    raise CapturedCoordinates

            native.NearestNeighbors = CaptureNeighbors
    if args.gpu_ready_marker:
        original_neighbors = native.NearestNeighbors

        class MarkCpuPhase(original_neighbors):
            def fit(self, *args_fit, **kwargs):
                args.gpu_ready_marker.touch()
                return super().fit(*args_fit, **kwargs)

        native.NearestNeighbors = MarkCpuPhase

    plan = json.loads((SOURCE / "schedule.json").read_text())
    pair, target = next((p, t) for p in plan["pairs"] for t in p["targets"] if t["id"] == args.layer)
    left, right = pair["left"], pair["right"]
    args.output.absolute().parent.mkdir(parents=True, exist_ok=True)
    start = monotonic()
    a = ad.read_h5ad(SOURCE / "inputs" / f"{left}_raw.h5ad")
    b = ad.read_h5ad(SOURCE / "inputs" / f"{right}_raw.h5ad")
    prepared = monotonic()
    args.output.with_suffix(".prepared").touch()
    gate = args.output.with_suffix(".grant")
    while not gate.is_file():
        if monotonic() - prepared > 300:
            raise TimeoutError("GPU grant did not arrive")
        sleep(0.04)
    admitted = monotonic()
    if not args.legacy:
        deterministic_uniform_ot((a.n_obs, b.n_obs, target["expected_cells"]), PARAMETERS["num_projections"])
    if args.legacy:
        raise ValueError("Use the pinned deterministic uniform-mass solver")
    from quantile_cache import add_cache
    ot_cache = add_cache(direct_sort=True, shared_plan=True)
    np.random.seed(42)
    try:
        result = native.Generate_spatialz(a, b, adata1_id=left, adata2_id=right,
                                          alpha=target["alpha"], **PARAMETERS)
    except CapturedCoordinates:
        result = None
    if result is not None:
        assert result.shape == (target["expected_cells"], a.n_vars)
        assert np.isfinite(result.X).all() and np.isfinite(result.obsm["spatial"]).all()
        result.obs["slice_id"] = args.layer
        result.obs["data_type"] = "synthetic"
        result.obs["depth_um"] = target["depth_um"]
        write_layer(result, args.output)
    receipt = {
        "mode": args.mode, "layer": args.layer, "seconds": monotonic() - start,
        "ot_variant": "uniform_quantile_cache+direct_sort+shared_columns", "ot_cache": ot_cache,
        "input_load_seconds": prepared - start, "grant_wait_seconds": admitted - prepared,
        "device": os.environ["CUDA_VISIBLE_DEVICES"], "torch": torch.__version__,
        "deterministic": not args.legacy,
        "fixed_original_uniform_mass_scan": not args.legacy,
        "mender_workers": args.mender_workers or (3 if args.mode == "optimized" else 200),
        "parameters": PARAMETERS,
    }
    args.output.with_suffix(".json").write_text(json.dumps(receipt, indent=2) + "\n")
    print(json.dumps(receipt), flush=True)


if __name__ == "__main__":
    main()

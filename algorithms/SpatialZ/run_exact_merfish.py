"""Run pinned MERFISH SpatialZ with either its original or bounded streaming path."""

import argparse
from concurrent.futures import ProcessPoolExecutor
from contextlib import redirect_stderr, redirect_stdout
import json
import multiprocessing as mp
import os
from pathlib import Path
import subprocess
import sys
from time import monotonic

import anndata as ad
import h5py
import numpy as np
from scipy.sparse import csr_matrix

sys.path.insert(0, str(Path(__file__).resolve().parent / "optimized"))
import exact_sampling


SLICES = ("0.04", "0.09", "0.14", "0.19", "0.24")
INPUTS = ("merfish_4_paste.h5ad", "merfish_9_paste.h5ad", "merfish_14_paste.h5ad",
          "merfish_19_paste.h5ad", "merfish_24_paste.h5ad")
PARAMETERS = dict(n_cell=None, n_mag=1.0, lr=1e-5, nb_iter_max=1000, seed=42,
                  num_projections=80, cell_type_key="cell_class", syn_mode="default",
                  k_sam=50, micro_env_key="mender", Beta=1, add_obs_list=None,
                  device="cuda:0", verbose=True)


def prepare_inputs(data_dir, output):
    combined = ad.concat([ad.read_h5ad(data_dir / file) for file in INPUTS],
                         join="outer", merge="same")
    for name in SLICES:
        frame = combined[combined.obs["slice_id"].astype(str) == name].copy()
        if not frame.n_obs:
            raise ValueError(f"empty measured slice {name}")
        frame.obsm["spatial"] = frame.obsm["spatial"][:, :2].copy()
        frame.uns.clear()
        for key in list(frame.obsp):
            del frame.obsp[key]
        frame.obs["slice_id"] = name
        frame.obs["data_type"] = "real"
        write_layer(frame, output / f"{name}_raw.h5ad")


def write_layer(frame, path):
    temporary = path.with_name(f".{path.stem}.tmp.h5ad")
    frame.write_h5ad(temporary)
    temporary.replace(path)


def layer_names(pair, layers):
    left, right = pair
    return [f"{left}-{right}-{j}" for j in range(1, layers + 1)]


def generate_pair(output, pair, layers, rng, generate, retain=False):
    left, right = pair
    a = ad.read_h5ad(output / f"{left}_raw.h5ad")
    b = ad.read_h5ad(output / f"{right}_raw.h5ad")
    retained = []
    for j, name in enumerate(layer_names(pair, layers), 1):
        started = monotonic()
        if rng == "per-layer":
            np.random.seed(42)
        sim = generate(a.copy(), b.copy(), adata1_id=left, adata2_id=right,
                       alpha=1 - j / (layers + 1), **PARAMETERS)
        sim.obs["slice_id"] = name
        sim.obs["data_type"] = "synthetic"
        write_layer(sim, output / f"{name}.h5ad")
        if retain:
            retained.append(sim)
        del sim
        print(f"Saved {name} in {monotonic() - started:.3f} s", flush=True)
    return retained


def worker(output, pair, layers, rng, mender_workers):
    left, right = pair
    with (output / f"{left}-{right}.log").open("w", buffering=1) as log:
        with redirect_stdout(log), redirect_stderr(log):
            exact_sampling.configure_mender(mender_workers)
            generate_pair(output, pair, layers, rng, exact_sampling.Generate_spatialz)


def concatenate(frames):
    categories = [frame.obs["slice_id"].iloc[0] for frame in frames]
    return ad.AnnData.concatenate(*frames, batch_key="slice_id", batch_categories=categories)


def merge_dense_shards(paths, destination):
    """Use the legacy metadata merge and stream the main dense matrix to HDF5."""
    common_obsm = None
    shapes = []
    for path in paths:
        with h5py.File(path, "r") as source:
            expression = source["X"]
            if (not isinstance(expression, h5py.Dataset) or expression.ndim != 2
                    or expression.dtype != np.dtype("float32") or "raw" in source
                    or len(source["layers"])):
                return False
            shapes.append(expression.shape)
            keys = set(source["obsm"])
            common_obsm = keys if common_obsm is None else common_obsm & keys
    metadata = []
    for path, shape in zip(paths, shapes):
        frame = ad.read_h5ad(path, backed="r")
        try:
            if metadata and not frame.var_names.equals(metadata[0].var_names):
                return False
            metadata.append(ad.AnnData(
                X=csr_matrix(shape, dtype=np.float32), obs=frame.obs, var=frame.var,
                obsm={key: frame.obsm[key] for key in sorted(common_obsm)},
            ))
        finally:
            frame.file.close()
    merged = concatenate(metadata)
    if not merged.var_names.equals(metadata[0].var_names):
        return False
    temporary = destination.with_name(f".{destination.stem}.tmp.h5ad")
    merged.write_h5ad(temporary)
    with h5py.File(temporary, "r+") as target:
        del target["X"]
        matrix = target.create_dataset("X", shape=merged.shape, dtype=np.float32)
        with h5py.File(paths[0], "r") as source:
            for key, value in source["X"].attrs.items():
                matrix.attrs[key] = value
        offset = 0
        for path in paths:
            with h5py.File(path, "r") as source:
                expression = source["X"]
                for start in range(0, expression.shape[0], 4096):
                    stop = min(start + 4096, expression.shape[0])
                    matrix[offset + start:offset + stop] = expression[start:stop]
                offset += expression.shape[0]
    temporary.replace(destination)
    return True


def merge(output, pairs, layers, retained=None):
    raw_paths = [output / f"{name}_raw.h5ad" for name in SLICES]
    layer_paths = [output / f"{name}.h5ad"
                   for pair in pairs for name in layer_names(pair, layers)]
    destination = output / "merged.h5ad"
    if retained is None and merge_dense_shards(raw_paths + layer_paths, destination):
        return "chunked-dense"
    raw = [ad.read_h5ad(path) for path in raw_paths]
    if retained is None:
        retained = [ad.read_h5ad(path) for path in layer_paths]
    write_layer(concatenate(raw + retained), destination)
    return "legacy"


def available_memory(gpu):
    with open("/proc/meminfo") as stream:
        host_free = next(int(line.split()[1]) // 1024 for line in stream
                         if line.startswith("MemAvailable:"))
    query = subprocess.run(
        ["nvidia-smi", "--id", gpu, "--query-gpu=memory.free",
         "--format=csv,noheader,nounits"], check=True, capture_output=True, text=True,
    )
    return host_free, int(query.stdout.strip())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--mode", choices=("original", "sampling", "stream"), required=True)
    parser.add_argument("--rng", choices=("per-layer", "continuous"), default="per-layer")
    parser.add_argument("--pairs", type=int, choices=range(1, 5), default=4)
    parser.add_argument("--layers", type=int, default=3)
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument("--mender-workers", type=int, default=3)
    parser.add_argument("--host-budget-mib", type=int)
    parser.add_argument("--gpu-budget-mib", type=int)
    parser.add_argument("--host-per-job-mib", type=int)
    parser.add_argument("--gpu-per-job-mib", type=int)
    args = parser.parse_args()
    if min(args.layers, args.jobs, args.mender_workers) < 1:
        parser.error("layers, jobs and MENDER worker count must be positive")
    if args.jobs > 1 and (args.mode != "stream" or args.rng != "per-layer"):
        parser.error("parallel pairs require streaming with independent per-layer seeds")
    # Pin one physical device for all pair workers.
    visible = os.environ.get("CUDA_VISIBLE_DEVICES", "")
    if not visible or "," in visible:
        parser.error("set CUDA_VISIBLE_DEVICES to exactly one GPU")
    jobs = min(args.jobs, args.pairs)
    if jobs > 1:
        reservations = (args.host_budget_mib, args.gpu_budget_mib,
                        args.host_per_job_mib, args.gpu_per_job_mib)
        if any(value is None or value < 1 for value in reservations):
            parser.error("set positive host and GPU budgets and per-job peak reservations")
        if not visible.startswith("GPU-"):
            parser.error("use the physical GPU UUID for parallel memory admission")
        host_free, gpu_free = available_memory(visible)
        host_budget = min(args.host_budget_mib, max(0, host_free - args.host_per_job_mib))
        gpu_budget = min(args.gpu_budget_mib, max(0, gpu_free - args.gpu_per_job_mib))
        jobs = min(jobs, host_budget // args.host_per_job_mib,
                   gpu_budget // args.gpu_per_job_mib)
        if jobs < 1:
            parser.error("the resource budgets cannot admit one pair")
    started = monotonic()
    args.out.mkdir(parents=True, exist_ok=False)
    pairs = list(zip(SLICES, SLICES[1:]))[:args.pairs]
    print(f"Mode={args.mode} pairs={len(pairs)} layers={args.layers} jobs={jobs}",
          flush=True)
    prepare_inputs(args.data_dir, args.out)
    np.random.seed(42)
    if args.mode == "stream":
        if jobs == 1:
            for pair in pairs:
                worker(args.out, pair, args.layers, args.rng, args.mender_workers)
        else:
            with ProcessPoolExecutor(max_workers=jobs, mp_context=mp.get_context("spawn")) as pool:
                futures = [pool.submit(worker, args.out, pair, args.layers,
                                       args.rng, args.mender_workers) for pair in pairs]
                for future in futures:
                    future.result()
        retained = None
    else:
        generate = (exact_sampling.load_native().Generate_spatialz if args.mode == "original"
                    else exact_sampling.Generate_spatialz)
        retained = []
        for pair in pairs:
            retained.extend(generate_pair(args.out, pair, args.layers, args.rng,
                                          generate, retain=True))
    generation_finished = monotonic()
    merge_mode = merge(args.out, pairs, args.layers, retained)
    receipt = {
        "mode": args.mode,
        "pairs": pairs,
        "layers_per_pair": args.layers,
        "rng": args.rng,
        "jobs": jobs,
        "mender_workers": args.mender_workers if args.mode == "stream" else 200,
        "merge_mode": merge_mode,
        "gpu": visible,
        "parameters": PARAMETERS,
        "generation_and_writes_seconds": generation_finished - started,
        "merge_seconds": monotonic() - generation_finished,
        "wall_seconds": monotonic() - started,
    }
    (args.out / "receipt.json").write_text(json.dumps(receipt, indent=2) + "\n")
    print(json.dumps(receipt), flush=True)


if __name__ == "__main__":
    main()

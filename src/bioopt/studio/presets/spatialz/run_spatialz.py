"""Run one deterministic official SpatialZ MERFISH layer and persist evidence."""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys
import time

import anndata as ad
import numpy as np
import scipy.sparse as sp


PINNED_INPUTS = (
    ("merfish_4_paste.h5ad", "0.04"),
    ("merfish_9_paste.h5ad", "0.09"),
)
LAYER = {"id": "alpha_0p75", "left": "0.04", "right": "0.09", "alpha": 0.75, "seed": 42}
PARAMETERS = {
    "device": "cuda:0",
    "n_cell": None,
    "k_neighbors": 1,
    "n_mag": 1.0,
    "lr": 1e-5,
    "nb_iter_max": 1000,
    "num_projections": 80,
    "cell_type_key": "cell_class",
    "syn_mode": "default",
    "k_sam": 50,
    "micro_env_key": "mender",
    "Beta": 1,
    "add_obs_list": None,
    "verbose": True,
}


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def load_spatialz(path):
    spec = importlib.util.spec_from_file_location("bioopt_spatialz_workload", path)
    if spec is None or spec.loader is None:
        raise ValueError(f"cannot import SpatialZ entrypoint: {path}")
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(path.parent))
    spec.loader.exec_module(module)
    if not callable(getattr(module, "Generate_spatialz", None)):
        raise ValueError("implementation does not expose Generate_spatialz")
    return module


def load_pair(directory):
    paths = [directory / filename for filename, _ in PINNED_INPUTS]
    missing = [str(path) for path in paths if not path.is_file()]
    if missing:
        raise FileNotFoundError(
            "the MERFISH example requires the official pair files: " + ", ".join(missing)
        )
    # The upstream reproduction script concatenates inputs with an outer join
    # before selecting slice_id, preserving its gene/index alignment behavior.
    combined = ad.concat([ad.read_h5ad(path) for path in paths], join="outer", merge="same")
    if "slice_id" not in combined.obs:
        raise ValueError("MERFISH inputs must include obs['slice_id']")
    frames = {}
    for _, slice_id in PINNED_INPUTS:
        frame = combined[combined.obs["slice_id"].astype(str) == slice_id].copy()
        if frame.n_obs == 0:
            raise ValueError(f"no cells for official MERFISH slice_id={slice_id}")
        if "spatial" not in frame.obsm or "cell_class" not in frame.obs:
            raise ValueError("each MERFISH slice must have obsm['spatial'] and obs['cell_class']")
        frame.obsm["spatial"] = np.asarray(frame.obsm["spatial"])[:, :2]
        # Match the published benchmark's cleanup before calling SpatialZ.
        frame.uns.clear()
        for key in list(frame.obsp):
            del frame.obsp[key]
        frames[slice_id] = frame
    if not frames[LAYER["left"]].var_names.equals(frames[LAYER["right"]].var_names):
        raise ValueError("the selected MERFISH slices have different gene ordering")
    return paths, frames


def dense(matrix):
    return matrix.toarray() if sp.issparse(matrix) else np.asarray(matrix)


def atomic_json(path, value):
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--implementation", type=Path, required=True)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()

    implementation = args.implementation.resolve(strict=True)
    data_dir = args.data_dir.resolve(strict=True)
    output = args.output_dir.resolve(strict=True)
    if not implementation.is_file() or not output.is_dir():
        parser.error("implementation must be a file and output-dir must be an existing directory")
    started = time.monotonic()
    module = load_spatialz(implementation)
    input_paths, frames = load_pair(data_dir)
    left = frames[LAYER["left"]]
    right = frames[LAYER["right"]]

    # Each synthetic layer gets its own seed. The initial example has one layer;
    # later presets may add layers without coupling their expression draws.
    np.random.seed(LAYER["seed"])
    result = module.Generate_spatialz(
        left.copy(),
        right.copy(),
        adata1_id=LAYER["left"],
        adata2_id=LAYER["right"],
        alpha=LAYER["alpha"],
        **PARAMETERS,
    )

    expression = dense(result.X)
    coordinates = np.asarray(result.obsm["spatial"])
    labels = np.asarray(result.obs["cell_class"].astype(str), dtype=str)
    cell_names = np.asarray(result.obs_names.astype(str), dtype=str)
    gene_names = np.asarray(result.var_names.astype(str), dtype=str)
    for name, array in (("expression", expression), ("coordinates", coordinates)):
        if not np.isfinite(array).all():
            raise ValueError(f"SpatialZ returned non-finite values in {name}")
    if expression.shape != (len(labels), len(gene_names)):
        raise ValueError("SpatialZ returned inconsistent expression/annotation dimensions")
    if coordinates.shape != (len(labels), 2):
        raise ValueError("SpatialZ returned an unexpected coordinate shape")

    result_path = output / "result.npz"
    temp_result = output / f".result.{os.getpid()}.tmp.npz"
    np.savez_compressed(
        temp_result,
        expression=expression,
        coordinates=coordinates,
        labels=labels,
        cell_names=cell_names,
        gene_names=gene_names,
    )
    temp_result.replace(result_path)
    h5ad_tmp = output / f".result.{os.getpid()}.tmp.h5ad"
    result.write_h5ad(h5ad_tmp)
    h5ad_tmp.replace(output / "result.h5ad")

    receipt = {
        "preset": "spatialz-merfish",
        "repository": "https://github.com/senlin-lin/SpatialZ",
        "repository_ref": "e1b5ed01e933729149e08399febca08db16ced14",
        "implementation_file": implementation.name,
        "implementation_sha256": sha256(implementation),
        "input_files": [
            {"name": path.name, "sha256": sha256(path)} for path in input_paths
        ],
        "layer": LAYER,
        "parameters": PARAMETERS,
        "shape": list(expression.shape),
        "expression_dtype": str(expression.dtype),
        "coordinate_dtype": str(coordinates.dtype),
        "elapsed_seconds": time.monotonic() - started,
    }
    atomic_json(output / "receipt.json", receipt)
    print(json.dumps(receipt, sort_keys=True), flush=True)


if __name__ == "__main__":
    main()

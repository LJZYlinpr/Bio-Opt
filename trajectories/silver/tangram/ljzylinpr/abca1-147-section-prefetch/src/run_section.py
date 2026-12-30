"""Run full cell-level Tangram for one complete ABCA-1 measured section."""

import argparse
import json
import os
from pathlib import Path
import time

import anndata as ad
import numpy as np
import pandas as pd
from scipy.sparse import csr_matrix
import tangram as tg
import torch

from config import ALIASES, REGIONS


ROOT = Path(__file__).resolve().parents[1]
SEED, MAX_REFERENCE = 42, 8000


def reference_counts(spatial, rng):
    present = spatial.obs["ccf_division"].astype(str).replace(ALIASES).value_counts()
    weights = np.asarray([present.get(name, 0) for name in REGIONS], dtype=float)
    if weights.sum() == 0:
        weights[:] = 1
    pools = {}
    for name, weight in zip(REGIONS, weights):
        if weight == 0:
            continue
        with np.load(ROOT / "reference" / f"{name}.npz", allow_pickle=False) as f:
            column = pd.Index(f["gene_ids"]).get_indexer(spatial.var_names)
            assert (column >= 0).all()
            counts = f["counts"][:, column]
            keep = np.count_nonzero(counts, axis=1) >= 10
            obs = pd.DataFrame(dict(reference_division=name, library=f["library"][keep],
                                    reference_source_row=f["source_rows"][keep]),
                               index=[f"{name}:{s}" for s in f["labels"][keep]])
            pools[name] = (counts[keep], obs)
    capacities = np.asarray([len(pools[name][1]) if name in pools else 0 for name in REGIONS])
    # Allocate cells only to anatomical divisions seen in the target. A slice
    # dominated by one division may use fewer than the global reference ceiling.
    capacities[weights == 0] = 0
    limit = min(MAX_REFERENCE, int(capacities.sum()))
    goal = limit * weights / weights.sum()
    count = np.minimum(np.floor(goal).astype(int), capacities)
    while count.sum() < limit:
        slack = capacities - count
        chosen = int(np.argmax(np.where(slack > 0, goal - count, -np.inf)))
        count[chosen] += 1
    selected, annotations, allocation = [], [], {}
    for n, name in zip(count, REGIONS):
        if n:
            matrix, obs = pools[name]
            sampled = np.sort(rng.choice(len(obs), size=n, replace=False))
            selected.append(matrix[sampled])
            annotations.append(obs.iloc[sampled])
            allocation[name] = int(n)
    return np.concatenate(selected), pd.concat(annotations), allocation


def expression(counts, training):
    totals = counts[:, training].sum(axis=1, dtype=np.float32)
    factors = np.divide(10000., totals, out=np.zeros_like(totals), where=totals > 0)
    x = counts.astype(np.float32)
    x *= factors[:, None]
    np.log1p(x, out=x)
    return x, totals > 0


def gene_pearson(a, b):
    a, b = a.astype(np.float64), b.astype(np.float64)
    a -= a.mean(0)
    b -= b.mean(0)
    den = np.linalg.norm(a, axis=0) * np.linalg.norm(b, axis=0)
    return np.divide(np.sum(a * b, axis=0), den, out=np.full(den.shape, np.nan), where=den > 0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("section")
    parser.add_argument("--epochs", type=int, default=1000)
    parser.add_argument("--attempt", type=int, default=1)
    args = parser.parse_args()
    start = time.monotonic()
    if torch.cuda.device_count() != 1:
        raise RuntimeError("the section worker requires exactly one CUDA device")
    torch.cuda.reset_peak_memory_stats()
    target = ad.read_h5ad(ROOT / "inputs" / f"{args.section}.h5ad")
    out = ROOT / "sections" / args.section
    partial = out.with_suffix(f".attempt{args.attempt}")
    partial.mkdir()
    rng = np.random.default_rng(SEED + int(args.section))
    ref, ref_obs, allocation = reference_counts(target, rng)
    holdout = np.zeros(target.n_vars, dtype=bool)
    holdout[np.random.default_rng(SEED).choice(target.n_vars, size=224, replace=False)] = True
    ref_detected = np.count_nonzero(ref, axis=0) >= 10
    spatial_detected = np.count_nonzero(target.X, axis=0) >= 10
    training = (~holdout) & ref_detected & spatial_detected
    training_ids = target.var_names[training].tolist()
    if len(training_ids) < 100:
        raise ValueError(f"only {len(training_ids)} eligible shared training genes")
    ref_x, ref_ok = expression(ref, training)
    spatial_x, spatial_ok = expression(target.X, training)
    # Reference cells with no signal in training genes cannot be scored.
    ref_x, ref_obs = ref_x[ref_ok], ref_obs.iloc[ref_ok]
    if len(ref_x) < 100:
        raise ValueError("too few reference cells have signal")
    reference = ad.AnnData(csr_matrix(ref_x[:, training]), obs=ref_obs,
                           var=target.var.loc[training_ids].copy())
    spatial = ad.AnnData(spatial_x[:, training], obs=pd.DataFrame(index=target.obs_names),
                         var=target.var.loc[training_ids].copy())
    print(f"SECTION {args.section} {target.n_obs} target × {len(ref_x)} reference × "
          f"{len(training_ids)} training genes", flush=True)
    tg.pp_adatas(reference, spatial, genes=training_ids, gene_to_lowercase=False)
    training_start = time.monotonic()
    mapping = tg.map_cells_to_space(
        reference, spatial, cv_train_genes=training_ids, mode="cells",
        device="cuda:0", num_epochs=args.epochs, random_state=SEED,
        density_prior="uniform", lambda_d=1, verbose=True,
    )
    fit_seconds = time.monotonic() - training_start
    assert mapping.shape == (len(ref_obs), target.n_obs)
    assert mapping.obs_names.equals(ref_obs.index) and mapping.var_names.equals(target.obs_names)
    assert np.isfinite(mapping.X).all() and np.min(mapping.X) >= 0
    row_error = float(np.max(np.abs(mapping.X.sum(axis=1, dtype=np.float64) - 1)))
    assert row_error < 1e-5
    peak_alloc = torch.cuda.max_memory_allocated()
    peak_reserved = torch.cuda.max_memory_reserved()
    projected = mapping.X.T @ ref_x
    assert projected.shape == target.shape and np.isfinite(projected).all()
    target.obs["tangram_training_signal"] = spatial_ok
    mapping.var = mapping.var.join(target.obs)
    mapping.varm["spatial"] = target.obsm["spatial"].copy()
    mapping.varm["native_xyz_mm"] = target.obsm["native_xyz_mm"].copy()
    mapping.uns["reference_division_allocation_before_training_filter"] = allocation
    mapping.uns["source_section"] = args.section
    mapping.write_h5ad(partial / "cell_to_space.h5ad")
    var = target.var.copy()
    var["tangram_train"] = training
    var["tangram_held_out"] = holdout
    var["reference_detected"] = ref_detected
    var["target_detected"] = spatial_detected
    output = ad.AnnData(projected, obs=target.obs.copy(), var=var)
    output.obsm["spatial"] = target.obsm["spatial"].copy()
    output.obsm["native_xyz_mm"] = target.obsm["native_xyz_mm"].copy()
    output.uns["section"] = args.section
    output.uns["spatial_frame"] = str(target.uns["spatial_frame"])
    output.write_h5ad(partial / "projected_expression.h5ad")
    eval_columns = holdout & ref_detected & spatial_detected
    pearson = gene_pearson(spatial_x[:, eval_columns], projected[:, eval_columns])
    valid = np.isfinite(pearson)
    heldout_score = float(np.median(pearson[valid])) if valid.any() else None
    receipt = dict(
        section=args.section, spatial_cells=target.n_obs, reference_cells=len(ref_obs),
        reference_allocation=allocation, genes=target.n_vars, trained_genes=int(training.sum()),
        held_out_evaluable=int(valid.sum()), held_out_median_pearson_r=heldout_score,
        target_cells_with_training_signal=int(spatial_ok.sum()),
        native_coordinates_available=int(target.obs.native_coordinates_available.sum()),
        gpu=os.environ["CUDA_VISIBLE_DEVICES"], gpu_model=torch.cuda.get_device_name(0),
        gpu_allocated_peak_gib=peak_alloc / 2**30, gpu_reserved_peak_gib=peak_reserved / 2**30,
        epochs=args.epochs, seed=SEED, mode="cells", fit_seconds=fit_seconds,
        wall_seconds=time.monotonic() - start, mapping_max_row_sum_error=row_error)
    (partial / "receipt.json").write_text(json.dumps(receipt, indent=2) + "\n")
    partial.rename(out)
    print(json.dumps(receipt), flush=True)


if __name__ == "__main__":
    main()

import argparse
from hashlib import sha256
from pathlib import Path
import json
import math
import os
import sys
from time import monotonic

import anndata as ad
import numpy as np
import pandas as pd
from scipy.sparse import csr_matrix
import tangram as tg
from tangram import mapping_optimizer
import torch


RUN = Path(__file__).resolve().parent
RUNS = RUN.parent
SMALL = RUNS / "tangram-abca1-slice-Bmpq4O"
FULL = RUNS / "tangram-abca1-full-Vc5liI"
sys.path.insert(0, str(FULL / "scripts"))
from run_section import expression, gene_pearson, reference_counts

SEED = 42


def inputs(section):
    target = ad.read_h5ad(FULL / "inputs" / f"{section}.h5ad")
    ref, ref_obs, _ = reference_counts(target, np.random.default_rng(SEED + int(section)))
    holdout = np.zeros(target.n_vars, dtype=bool)
    holdout[np.random.default_rng(SEED).choice(target.n_vars, size=224, replace=False)] = True
    ref_detected = np.count_nonzero(ref, axis=0) >= 10
    spatial_detected = np.count_nonzero(target.X, axis=0) >= 10
    training_mask = (~holdout) & ref_detected & spatial_detected
    training = target.var_names[training_mask].tolist()
    source, ok = expression(ref, training_mask)
    source = source[ok]
    target_values, _ = expression(target.X, training_mask)
    reference = ad.AnnData(csr_matrix(source[:, training_mask]), obs=ref_obs.iloc[ok],
                           var=target.var.loc[training].copy())
    fit_target = ad.AnnData(target_values[:, training_mask],
                            obs=pd.DataFrame(index=target.obs_names),
                            var=target.var.loc[training].copy())
    return reference, fit_target, training, target_values, source, holdout & ref_detected & spatial_detected


def digest(values):
    return sha256(json.dumps(list(values), ensure_ascii=True).encode()).hexdigest()

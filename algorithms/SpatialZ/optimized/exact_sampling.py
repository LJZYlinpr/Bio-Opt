"""Reuse the original geometry, cell labeling and MENDER with grouped expression draws."""

import ctypes
import importlib.util
import multiprocessing as mp
import os
from pathlib import Path
from types import SimpleNamespace

import numpy as np


ROOT = Path(__file__).resolve().parent


def load_native():
    path = ROOT.parent / "original" / "SpatialZ.py"
    spec = importlib.util.spec_from_file_location("spatialz_pinned_original", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_native = load_native()
_original_expression = _native.synthesize_gene_expression
_original_mender = _native.MENDER.MENDER
_library = None


def gather_function(dtype):
    library_path = os.environ.get("SPATIALZ_EXACT_KERNEL")
    if library_path is None or dtype not in (np.dtype("float32"), np.dtype("float64")):
        return None
    global _library
    if _library is None:
        _library = ctypes.CDLL(library_path)
        indices = np.ctypeslib.ndpointer(dtype=np.int64, flags="C_CONTIGUOUS")
        output = np.ctypeslib.ndpointer(dtype=np.float32, flags="C_CONTIGUOUS")
        for name, source_dtype in (("gather_f32", np.float32), ("gather_f64", np.float64)):
            function = getattr(_library, name)
            reference = np.ctypeslib.ndpointer(dtype=source_dtype, flags="C_CONTIGUOUS")
            function.argtypes = [reference, indices, output, ctypes.c_int64,
                                 ctypes.c_int64, ctypes.c_int]
            function.restype = None
    return _library.gather_f32 if dtype == np.dtype("float32") else _library.gather_f64


def synthesize_gene_expression(reference_adatas, query_adata, cell_type_key,
                               k_sam, micro_env_key, Beta):
    # The pinned workflow enters here with a dense, zero-initialized float32 query.
    if not (isinstance(query_adata.X, np.ndarray) and query_adata.X.dtype == np.float32):
        return _original_expression(
            reference_adatas, query_adata, cell_type_key, k_sam, micro_env_key, Beta)
    combined = reference_adatas[0].concatenate(reference_adatas[1:], batch_key="batch")
    reference = combined.X
    ref_types = combined.obs[cell_type_key].to_numpy()
    type_counts = combined.obs[cell_type_key].value_counts().to_dict()
    tree = _native.cKDTree(combined.obsm["spatial"])
    scores = _native.cosine_similarity(
        combined.obsm[micro_env_key], query_adata.obsm[micro_env_key])
    genes = np.arange(query_adata.n_vars)
    query_xy = query_adata.obsm["spatial"]
    kernel = gather_function(reference.dtype) if isinstance(reference, np.ndarray) else None
    if kernel is not None:
        reference = np.ascontiguousarray(reference)
    chunk_size = 256
    donor_buffer = np.empty((chunk_size, query_adata.n_vars), dtype=np.int64)
    output_buffer = np.empty((chunk_size, query_adata.n_vars), dtype=np.float32)
    row_buffer = np.empty(chunk_size, dtype=np.int64)
    threads = int(os.environ.get("OMP_NUM_THREADS", "4"))

    def flush(size):
        donors = donor_buffer[:size]
        if kernel is not None:
            kernel(reference, donors, output_buffer[:size], size, len(genes), threads)
            values = output_buffer[:size]
        elif isinstance(reference, np.ndarray):
            values = reference[donors, genes]
        else:
            flat = np.asarray(reference[donors.ravel(), np.tile(genes, size)])
            values = flat.reshape(size, len(genes))
        query_adata.X[row_buffer[:size]] = values

    valid_size = 0
    for row, cell_type in enumerate(query_adata.obs[cell_type_key]):
        count = type_counts.get(cell_type, 0)
        if not count:
            print(f"No cells of the same type found for cell index {row}")
            continue
        # Keep the scalar query and original order for equidistant neighbors.
        _, indices = tree.query(query_xy[row], k=min(k_sam, count))
        indices = np.atleast_1d(indices)
        donors = indices[ref_types[indices] == cell_type]
        if not len(donors):
            print(f"No valid cells of the same type found for cell index {row}")
            continue
        weights = np.exp(Beta * scores[donors, row])
        weights /= weights.sum()
        # NumPy computes the distribution and consumes the original global draw
        # stream. Group the same ordered draws for one query row into one call.
        choices = np.random.choice(np.arange(len(donors)), size=len(genes), p=weights)
        donor_buffer[valid_size] = donors[choices]
        row_buffer[valid_size] = row
        valid_size += 1
        if valid_size == chunk_size:
            flush(valid_size)
            valid_size = 0
    if valid_size:
        flush(valid_size)
    return query_adata


class CappedMender(_original_mender):
    workers = 3

    def run_representation_mp(self, requested, group_norm=False):
        self.group_norm = group_norm
        tasks = np.arange(len(self.batch_list))
        # MENDER's workers are CPU-only. Preserve the original Linux fork
        # context inside the pair process and close the pool after its map.
        with mp.get_context("fork").Pool(min(requested, self.workers, len(tasks))) as pool:
            descriptors = pool.map(self.mp_helper, tasks)
        self.adata_MENDER = descriptors[0].concatenate(descriptors[1:])
        self.adata_MENDER_dump = self.adata_MENDER.copy()


def configure_mender(workers):
    """Cap MENDER's existing worker pool while preserving the stage itself."""
    CappedMender.workers = workers
    _native.MENDER = SimpleNamespace(MENDER=CappedMender)


_native.synthesize_gene_expression = synthesize_gene_expression
Generate_spatialz = _native.Generate_spatialz

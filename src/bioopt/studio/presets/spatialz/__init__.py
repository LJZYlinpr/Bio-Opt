"""Optional SpatialZ workload preset for the generic BioOpt studio."""

from pathlib import Path


_HERE = Path(__file__).resolve().parent

DESCRIPTOR = {
    "id": "spatialz-merfish",
    "title": "SpatialZ · MERFISH example",
    "description": (
        "A small, deterministic MERFISH reconstruction workload for validating "
        "one implementation change per optimization round. The studio remains "
        "algorithm-agnostic; SpatialZ is only the first optional preset."
    ),
    "repository": "https://github.com/senlin-lin/SpatialZ",
    "ref": "e1b5ed01e933729149e08399febca08db16ced14",
    "data": "data/merfish",
    "hint": (
        "Use the pinned SpatialZ repository and the official MERFISH H5AD "
        "example files in data/merfish. The runner accepts a supplied data "
        "directory containing at least merfish_4_paste.h5ad and "
        "merfish_9_paste.h5ad."
    ),
    "plan": {
        "interpreter": "{quest}/env/bin/python",
        "workdir": ".",
        "setup_argv": [
            [
                "{host_python}",
                "{adapter}/setup.py",
                "{source}",
                "{quest}/env",
            ],
        ],
        "run": [
            "{python}",
            "{adapter}/run_spatialz.py",
            "--implementation",
            "{source}/SpatialZ.py",
            "--data-dir",
            "{data}",
            "--output-dir",
            "{output}",
        ],
        "outputs": ["result.npz", "result.h5ad", "receipt.json"],
        "claim_scope": (
            "The measured workload covers the unmodified SpatialZ default "
            "expression-generation path for the official MERFISH slices "
            "0.04 and 0.09 and one synthetic layer at alpha=0.75. It does not "
            "establish performance or equivalence for other datasets, slice "
            "pairs, alpha values, algorithms, or full-volume reconstruction."
        ),
        "timing_scope": (
            "Command wall time includes Python startup, loading the official slices, "
            "generating one layer, and writing NPZ, H5AD and run metadata. "
            "Verification runs separately."
        ),
        "equivalence_contract": (
            "For the same pinned two-slice input and seed 42, expression "
            "values, XY coordinates, cell labels, cell names, and gene names "
            "must have identical shapes and dtypes and compare elementwise "
            "exactly. Wall time is measured separately and is not part of "
            "equivalence."
        ),
        "validate": [
            "{python}",
            "{adapter}/verify_pair.py",
            "--baseline",
            "{baseline}",
            "--candidate",
            "{candidate}",
        ],
    },
    "adapter_files": {
        "setup.py": _HERE / "setup.py",
        "smoke.py": _HERE / "smoke.py",
        "run_spatialz.py": _HERE / "run_spatialz.py",
        "verify_pair.py": _HERE / "verify_pair.py",
        "constraints.txt": _HERE / "constraints.txt",
        "requirements.lock": _HERE / "requirements.lock",
        "torch-requirement.txt": _HERE / "torch-requirement.txt",
    },
}

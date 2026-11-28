"""Import-only preflight; intentionally performs no model or CUDA workload."""

import argparse
import importlib.util
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("entrypoint", type=Path)
    path = parser.parse_args().entrypoint.resolve(strict=True)

    import anndata  # noqa: F401
    import MENDER  # noqa: F401
    import numpy  # noqa: F401
    import ot  # noqa: F401
    import pandas  # noqa: F401
    import scanpy  # noqa: F401
    import scipy  # noqa: F401
    import sklearn  # noqa: F401
    import squidpy  # noqa: F401
    import torch
    import tqdm  # noqa: F401

    if torch.version.cuda != "11.8":
        raise SystemExit(f"expected CUDA 11.8 PyTorch wheel, found {torch.version.cuda!r}")
    arch_flags = torch._C._cuda_getArchFlags()
    if not arch_flags or "sm_70" not in arch_flags.split():
        raise SystemExit("the installed PyTorch wheel does not include V100 (sm_70) support")

    spec = importlib.util.spec_from_file_location("bioopt_spatialz_import_check", path)
    if spec is None or spec.loader is None:
        raise SystemExit(f"cannot import SpatialZ entrypoint: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if not callable(getattr(module, "Generate_spatialz", None)):
        raise SystemExit("SpatialZ.py does not expose Generate_spatialz")
    print("SpatialZ dependency imports and V100 wheel metadata are ready; no workload was run.")


if __name__ == "__main__":
    main()

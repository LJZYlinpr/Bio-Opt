"""Opt-in host stage boundaries with optional PyTorch allocator snapshots."""
from contextlib import contextmanager
import json
import os
import time


def _snapshot():
    # An optional measurement must never raise through the workload.
    try:
        return _allocator_stats()
    except Exception as exc:
        return {"unavailable": type(exc).__name__}


def _allocator_stats():
    import torch
    if not torch.cuda.is_initialized():
        return None
    dev = torch.cuda.current_device()
    stats = torch.cuda.memory_stats(dev)
    return dict(device=dev, allocated_bytes=torch.cuda.memory_allocated(dev),
                reserved_bytes=torch.cuda.memory_reserved(dev),
                inactive_split_bytes=stats.get("inactive_split_bytes.all.current"),
                allocation_retries=stats.get("num_alloc_retries"), ooms=stats.get("num_ooms"))


@contextmanager
def stage(name, *, cuda=False, path=None):
    """Append a host-time interval. Never synchronize CUDA or reset application peaks."""
    path = path or os.environ.get("BIOOPT_WATCH_STAGES")
    if not path:
        yield
        return
    row = {"name": str(name), "pid": os.getpid(), "complete": False}
    if cuda:
        row["cuda_before"] = _snapshot()
    row["start"] = time.time()
    try:
        yield
        row["complete"] = True
    finally:
        row["end"] = time.time()
        if cuda:
            row["cuda_after"] = _snapshot()
        try:
            with open(path, "a", encoding="utf8") as stream:
                stream.write(json.dumps(row, ensure_ascii=True) + "\n")
        except (OSError, ValueError, TypeError):
            # Preserve the original exit status even if storage is unavailable.
            pass

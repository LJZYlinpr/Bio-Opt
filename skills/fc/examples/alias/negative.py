"""Check whether a consumer can edit one output without changing the other."""
import numpy as np

FIELDS = dict(inputs=["sample"], intermediate=["total"],
              final=["normalized", "reference"], effects=["summary"], state=["ready"])
ALIAS_HISTORY = 2
ALIAS_PATHS = {"inputs": [("sample",)], "final": [("normalized",), ("reference",)]}


def prepare(seed):
    return np.arange(seed, seed + 8, dtype="f8")


def inputs(x):
    return {"sample": x}


def observe():
    return {"ready": True}


def fault_effects(x):
    return {"summary": x.sum()}


def run(x, arm, hit, fail):
    hit("A", "fast" if "A" in arm else "baseline")
    total = np.add.reduce(x) if "A" in arm else x.sum()
    hit("B", "fast" if "B" in arm else "baseline")
    if "B" in arm:
        normalized = x.view()  # Incorrectly shares input storage.
    else:
        normalized = x.copy().view()
    if fail:
        fail()
    return dict(intermediate={"total": total},
                final={"normalized": normalized, "reference": x.view()},
                effects={"summary": total})


def validate(x, result):
    return all(np.array_equal(x, value) for value in result["final"].values())

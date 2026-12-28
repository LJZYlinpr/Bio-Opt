"""Minimal trusted adapter with an input, two changes, and a downstream consumer."""
import random

FIELDS = dict(inputs=["values"], intermediate=["values"], final=["total"],
              effects=["input_after"], state=["rng"])


def prepare(seed):
    generator = random.Random(seed)
    return [generator.randrange(50) for _ in range(7)]


def inputs(case):
    return {"values": case}


def observe():
    return {"rng": random.getstate()}


def fault_effects(case):
    return {"input_after": case}


def run(case, arm, hit, fail):
    if "A" in arm:
        hit("A", "fast")
        values = [x * x for x in case]
    else:
        hit("A", "baseline")
        values = [x ** 2 for x in case]
    if "B" in arm:
        hit("B", "fast")
        total = sum(values)
    else:
        hit("B", "baseline")
        total = 0
        for value in values:
            total += value
    if fail is not None:
        fail()
    return dict(intermediate={"values": values}, final={"total": total},
                effects={"input_after": case})


def validate(case, result):
    return result["final"]["total"] == sum(x * x for x in case)

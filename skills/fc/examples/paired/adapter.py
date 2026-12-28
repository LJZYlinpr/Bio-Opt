"""Use only with the matching examples/paired/src directory."""
import random
import reduction

CASES = {
    "baseline": dict(label="原版自对照", features=["sum"], reason="记录原版路径"),
    "multiply": dict(label="等价整数乘法", features=["sum"], candidate="用乘法计算平方"),
    "fallback": dict(label="回退原版", features=["sum"], candidate="保留原算法"),
}


def run(case, variant, seed):
    rng = random.Random(seed)
    values = [rng.randint(-100, 100) for _ in range(11)]
    if variant == "baseline":
        total = reduction.original(values)
    else:
        total = reduction.dispatch(values, "products" if case == "multiply" else "fallback")
    result = reduction.consume(total, len(values))
    assert result == {"count": 11, "sum_of_squares": sum(v * v for v in values)}
    return result

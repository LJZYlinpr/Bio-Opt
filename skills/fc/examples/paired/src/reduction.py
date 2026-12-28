"""Tiny integer sum of squares. Both implementations support empty inputs."""

def original(values):
    return sum(x ** 2 for x in values)


def products(values):
    return sum(x * x for x in values)


def dispatch(values, mode):
    return products(values) if mode == "products" else original(values)


def consume(total, n):
    return {"count": n, "sum_of_squares": total}

"""Built-in task recipes supported by the generic studio."""


def builtins():
    from .spatialz import DESCRIPTOR

    return {DESCRIPTOR["id"]: DESCRIPTOR}

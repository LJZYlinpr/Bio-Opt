def original(x):
    return x+x

def alternate(x):
    return x*2

def wrapper(x, mode):
    if mode=="fallback":
        return original(x)
    return alternate(x)

def consumer(x):
    return x-1

def unused(x):
    return -x

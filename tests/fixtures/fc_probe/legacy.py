import toy
CASES={'special':dict(label='special',features=['toy'])}
def run(case,variant,seed):
    return toy.consumer(toy.original(seed))

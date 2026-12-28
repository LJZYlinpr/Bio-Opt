import toy
CASES={'special':dict(label='special',features=['toy'],candidate='first comparison')}
def run(case,variant,seed):
    return toy.consumer(toy.original(seed) if variant=='baseline' else toy.wrapper(seed,mode='new'))

import os
import sys
import toy

CASES={case:dict(features=['toy'],label=case,candidate='' if case=='original' else 'alternative')
       for case in ['special','fallback','mixed','external','original','failed','after','mismatch']}

def run(case, variant, seed):
    assert os.environ['PYTHONHASHSEED']=='42'
    print('PROBE',case,variant,seed,int(sys.getprofile() is not None),flush=True)
    if variant=='baseline':
        return toy.consumer(toy.original(seed))
    if case=='external':
        return seed*2-1
    fallback=case=='fallback' or (case=='mixed' and seed==71)
    x=toy.wrapper(seed,mode='fallback' if fallback else 'new')
    if case=='failed':
        raise RuntimeError('after dispatch')
    return toy.consumer(x)+int(case=='mismatch')

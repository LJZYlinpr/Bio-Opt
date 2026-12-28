import numpy as np
import toy

CASES={name:dict(label=name,features=['toy'],candidate='nul')
       for name in ('unicode','bytes','equal')}

def run(case,variant,seed):
    number=toy.original(seed)
    different=variant=='candidate' and case!='equal'
    label=(np.bytes_(b'\0' if different else b'') if case=='bytes'
           else np.str_('\0' if different else ''))
    return number,label

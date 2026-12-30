"""Actual Tangram CPU initialization only. Compare the entire FP32 array and RNG state."""
import hashlib, json, sys
from pathlib import Path
import numpy as np
import polar
from bioopt.watch import stage
def run(mode, shape, seed):
    np.random.seed(seed)
    with stage(f"init-{seed}"):
        if mode=="base":
            x=np.random.normal(0,1,shape).astype(np.float32)
        else:
            x=polar.normal(shape)
            if mode=="wrong":
                x.flat[-1]+=1.
    state=np.random.get_state()
    return [list(x.shape),str(x.dtype),hashlib.sha256(x).hexdigest(),
            state[0],hashlib.sha256(state[1]).hexdigest(),*state[2:]]
if __name__=="__main__":
    sizes = [((2048,12677),seed) for seed in (42,7,104,131)]
    result=[run(sys.argv[1],size,seed) for size,seed in sizes]
    Path(sys.argv[2]).write_text(json.dumps(result))

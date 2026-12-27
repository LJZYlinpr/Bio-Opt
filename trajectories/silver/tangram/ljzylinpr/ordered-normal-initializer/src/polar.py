import numpy as np, ctypes
from pathlib import Path
polar=ctypes.CDLL(str(Path(__file__).with_name('libpolar.so'))).polar
polar.argtypes=[ctypes.c_void_p]*3+[ctypes.c_int]
polar.restype=ctypes.c_int
def normal(shape):
    # Caller has just seeded MT19937, so there is no saved Gaussian.
    assert np.random.get_state()[3]==0
    n=int(np.prod(shape))
    y=np.empty(n,np.float32)
    tmp=np.empty(min(n,2**22),np.float32)
    start=0
    while n-start>=65536:
        size=min((n-start)//2*2,len(tmp)//2*2)
        u=np.random.random_sample(size)
        take=polar(u.ctypes.data,y[start:].ctypes.data,tmp.ctypes.data,size)
        if not take: break
        start+=take
        del u
    y[start:]=np.random.normal(0,1,n-start)
    return y.reshape(shape)
if __name__=='__main__':
    import time,json
    from hashlib import sha256
    rows=[]
    for n in [3,65537,2048*12677,6144*18811]:
        for a in ['base','new']:
            np.random.seed(42)
            t=time.monotonic()
            x=normal((n,)) if a=='new' else np.random.normal(0,1,n).astype(np.float32)
            dt=time.monotonic()-t
            state=np.random.get_state()
            value=[sha256(x).hexdigest(),sha256(state[1]).hexdigest(),*state[2:]]
            del x
            print(n,a,dt,value[0])
            if a=='base':ref=value
            else: assert value==ref
            rows.append(dict(n=n,mode=a,seconds=dt,fingerprint=value))
    Path('polar_check.json').write_text(json.dumps(rows,indent=2))

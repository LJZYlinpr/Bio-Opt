import numpy as np
from input_source import build

def matrix(state):
    a=build(state)
    x=a.X.toarray()
    z=x.astype(np.int32)
    assert np.array_equal(x,z) and z.min()>=0
    return z,a.obs_names.tolist(),a.obs.group.cat.codes.to_numpy(),a.obs.group.cat.categories.tolist()

def nearest(d):
    i=np.arange(len(d))
    top2=np.argpartition(d,1,axis=1)[:,:2]
    j=np.where(top2[:,0]==i,top2[:,1],top2[:,0])
    return j,d[i,j]

def validate_nearest(d,j,v):
    assert np.all(j!=np.arange(len(j)))
    for i in (0,1,len(d)//2,len(d)-1):
        assert v[i]==min(d[i,k] for k in range(len(d)) if k!=i)

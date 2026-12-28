"""Bray-Curtis on count-valued features. No ecological interpretation."""
import D03 as op
from observations import matrix,nearest,validate_nearest
from input_source import prepare
VARIANTS=op.VARIANTS
SCENARIOS=('observed',)

def run(state,variant):
    x,names,codes,labels=matrix(state)
    d=op.run((x,names),variant)
    j,v=nearest(d[4])
    return dict(counts=x,names=names,codes=codes,labels=labels,distances=d,indices=j,values=v)

def validate(state,out):
    op.validate((out['counts'],out['names']),out['distances'])
    validate_nearest(out['distances'][4],out['indices'],out['values'])

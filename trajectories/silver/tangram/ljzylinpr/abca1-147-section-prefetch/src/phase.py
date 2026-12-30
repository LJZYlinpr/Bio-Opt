import json,sys,os,subprocess as sp,time
from pathlib import Path
root=Path(__file__).resolve().parent
os.chdir(root)
mode,block,epochs=sys.argv[1:]
lanes=json.loads(Path('lanes.json').read_text())[block]
out=Path(f'{block}-{mode}')
out.mkdir()
py=str(Path.home()/'miniconda3/envs/tangram/bin/python')
jobs={}
devices={}
for gpu in lanes:
    g=sp.check_output(['nvidia-smi','-i',gpu,'--query-gpu=uuid,memory.used','--format=csv,noheader,nounits'],text=True)
    uuid,used=g.strip().split(', ')
    if int(used)>64: raise RuntimeError(f"GPU {gpu} busy, {used} MiB")
    devices[gpu]=uuid
start=time.time()
try:
    for gpu,keys in lanes.items():
        n=(int(gpu)-4)*10
        with (out/f'{gpu}.log').open('w') as log:
            jobs[gpu]=sp.Popen(['taskset','-c',f'{n}-{n+9}',py,'-u','worker_modes.py','cells',mode,str(out/f'{gpu}.json'),*keys,'--epochs',epochs],env=dict(os.environ,CUDA_VISIBLE_DEVICES=devices[gpu]),stdout=log,stderr=sp.STDOUT)
    print('started',start,devices,{k:p.pid for k,p in jobs.items()})
    while any(p.poll() is None for p in jobs.values()):
        for gpu,p in jobs.items():
            if p.poll() not in (None,0):raise RuntimeError(f'GPU {gpu} failed; see {out}/{gpu}.log')
        time.sleep(.25)
    assert all(p.returncode==0 for p in jobs.values())
    end=time.time()
finally:
    for p in jobs.values():
        if p.poll() is None:p.terminate()
    for p in jobs.values():p.wait()
(out/'timing.json').write_text(json.dumps(dict(start=start,end=end,seconds=end-start,devices=devices)))
print("finished",end-start)

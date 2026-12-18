from measure import sample
import subprocess,os,time,sys,json
from pathlib import Path
mode,name,rounds=sys.argv[1:]
out=Path('results')/name
out.mkdir()
env=os.environ.copy()
env.update(LD_LIBRARY_PATH=str(Path(mode).resolve())+':'+env['LD_LIBRARY_PATH'],ASCEND_GLOBAL_LOG_LEVEL=os.getenv('PROBE_LOG','3'),ASCEND_SLOG_PRINT_TO_STDOUT='1')
events=(out/'events.jsonl').open('w',buffering=1)
t=time.monotonic()
for i in range(4):
    r=sample('idle',t)
    print(json.dumps(r),file=events)
    assert not any(r['procs']) and max(r['hbm'])<3300
    time.sleep(.2)
ps=[]
try:
    for rank in [0,1]:
        ps.append(subprocess.Popen(['python3','-u','probes/pair.py',str(rank),str(out),rounds],env=env,stdout=(out/f'{rank}.log').open('w'),stderr=subprocess.STDOUT))
    while None in [p.poll() for p in ps]:
        row=sample('pair',t)
        row['sleep']=sum(1 for f in out.glob('sleep*.*'))
        row['wake']=sum(1 for f in out.glob('wake*.*'))
        print(json.dumps(row),file=events)
        if any(p.returncode not in (0,None) for p in ps):break
        if time.monotonic()-t>135+15*int(rounds):break
        time.sleep(.2)
finally:
    for p in ps:
        if p.poll() is None:p.terminate()
    for p in ps:
        try:p.wait(timeout=5)
        except subprocess.TimeoutExpired:p.kill();p.wait()
    time.sleep(3)
    print(json.dumps(sample('end',t)),file=events)
    print('exits',[p.returncode for p in ps])
assert all(p.returncode==0 for p in ps)

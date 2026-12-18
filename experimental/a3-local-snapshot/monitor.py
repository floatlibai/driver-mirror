from measure import sample
import sys,os,json,time,subprocess,statistics
from pathlib import Path
mode,rounds,name=sys.argv[1:4]
root=Path('results')/name
root.mkdir()
events=(root/'events.jsonl').open('w',buffering=1)
def emit(**kw):
    print(json.dumps(kw),file=events)
def read(label,t):
    row=sample(label,t)
    status=(proc/'status').read_text()
    row.update(i=i,delta=sum(row['hbm'])-sum(base),rss_kib=int(status.split('VmRSS:')[1].split()[0]),fds=len(list((proc/'fd').iterdir())))
    assert (proc/'stat').read_text().split()[21]==start
    emit(**row)
    return row
idle=[]
for _ in range(6):
    r=sample('idle')
    emit(**r)
    assert not any(r['procs']) and max(r['hbm'])<3300
    idle.append(r['hbm'])
    time.sleep(.2)
base=[statistics.median(x) for x in zip(*idle)]
assert all(max(x)-min(x)<=4 for x in zip(*idle))
print('base',base,flush=True)
env=os.environ.copy()
env.update(HANDSHAKE='1',LD_LIBRARY_PATH=str(Path(mode).resolve())+':'+env['LD_LIBRARY_PATH'],ASCEND_GLOBAL_LOG_LEVEL='3',ASCEND_SLOG_PRINT_TO_STDOUT='1')
with (root/'probe.log').open('w',buffering=1) as log:
    p=subprocess.Popen(['python3','-u','probes/tensor.py',rounds],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,env=env,text=True)
    proc=Path('/proc')/str(p.pid)
    start=(proc/'stat').read_text().split()[21]
    count=errors=0
    i=-1
    try:
        for line in p.stdout:
            t=time.monotonic()
            log.write(line)
            if '[ERROR]' in line: errors+=1
            if not line.startswith('PROBE '): continue
            words=line.split()
            tag=words[1]
            if tag=='active':
                i=int(words[2])
                while True:
                    r=read('active',t)
                    if r['delta']>int(os.getenv('PRESSURE_MIB','0'))+70:break
                    if time.monotonic()-t>6:raise RuntimeError(r)
                    time.sleep(.1)
                emit(label='identity',i=i,line=line.strip(),pid=p.pid,start=start)
                p.stdin.write('sleep\n');p.stdin.flush()
            elif tag=='asleep':
                r=read('closed',t)
                consecutive=0
                while consecutive<2:
                    time.sleep(.075)
                    r=read('draining',t)
                    ok=sum(max(0,v-b) for v,b in zip(r['hbm'],base))<=10 and not any(r['procs'])
                    consecutive=consecutive+1 if ok else 0
                    if time.monotonic()-t>12:raise RuntimeError(r)
                r=read('return',t)
                ready=time.monotonic()
                assert r['delta']<=10
                emit(label='image',i=i,bytes=int(words[3]))
                print("ready",i,r['delta'],round(r['relative_s'],3),flush=True)
                if i==0 or os.getenv('ALL_DELAYS'):
                    for delay in (3,10):
                        time.sleep(max(0,ready+delay-time.monotonic()))
                        assert read('after'+str(delay),ready)['delta']<=10
                if i==0 and os.getenv('BORROW'):
                    with (root/'borrow.log').open('w') as f:
                        b=subprocess.Popen(['python3','-u','probes/borrow.py'],stdout=f,stderr=subprocess.STDOUT)
                        try:
                            while b.poll() is None:
                                read('borrow',ready)
                                if time.monotonic()-ready>240: raise RuntimeError('loan timeout')
                                time.sleep(.3)
                        finally:
                            if b.poll() is None:b.kill();b.wait()
                        assert b.returncode==0
                    while read('reclaim',ready)['delta']>10:
                        if time.monotonic()-ready>265: raise RuntimeError('reclaim timeout')
                        time.sleep(.25)
                p.stdin.write('wake\n');p.stdin.flush()
            elif tag=='verified':
                count+=1
                emit(label='verified',i=i,line=line.strip())
            elif tag.startswith(('aclrtSnapShot','rtSnapShot','TsdClose','halProcessResDetach')):
                emit(label=tag,i=i,rc=int(words[2]),ms=float(words[3]))
        rc=p.wait()
        emit(label='exit',rc=rc,errors=errors,count=count)
        print('exit',rc,errors,count,flush=True)
        assert rc==errors==0 and count==int(rounds)
    finally:
        if p.poll() is None:
            p.stdin.close()
            try:p.wait(timeout=10)
            except subprocess.TimeoutExpired:p.kill();p.wait()
        time.sleep(3)
        emit(**sample('end'))

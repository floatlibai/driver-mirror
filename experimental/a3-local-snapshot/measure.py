import ctypes as c
import sys
import time
from pathlib import Path


class HBM(c.Structure):
    _fields_ = [
        ("size", c.c_ulonglong),
        ("freq", c.c_uint),
        ("used", c.c_ulonglong),
        ("temp", c.c_int),
        ("util", c.c_uint),
    ]


class Proc(c.Structure):
    _fields_ = [("pid", c.c_int), ("used", c.c_ulong)]


lib = c.CDLL("/usr/local/Ascend/driver/lib64/driver/libdcmi.so")
assert lib.dcmi_init() == 0

import subprocess, os, json
def sample(label, since=0):
    now=time.monotonic()
    row=dict(timestamp=time.time(),label=label,relative_s=now-since if since else 0,hbm=[],procs=[])
    for card,d in [(int(n),d) for n in os.getenv("CARDS","1").split(",") for d in (0,1)]:
        h=HBM()
        p=(Proc*4096)()
        n=c.c_int(4096)
        if lib.dcmi_get_device_hbm_info(card,d,c.byref(h)) or h.size!=65536:
            raise RuntimeError("DCMI HBM")
        row['hbm'].append(h.used)
        if lib.dcmi_get_device_resource_info(card,d,p,c.byref(n)) or not 0<=n.value<=4096:
            raise RuntimeError("DCMI process")
        row['procs'].append([(v.pid,v.used) for v in p[:n.value] if v.pid>0])
    return row

def run(mode,rounds,mib,out):
    out.mkdir()
    log=(out/'events.jsonl').open('w',buffering=1)
    def record(row):
        print(json.dumps(row),file=log)
    idle=[]
    for i in range(5):
        r=sample('idle')
        record(r)
        if any(r['procs']) or max(r['hbm'])>3300: raise RuntimeError(r)
        idle.append(r['hbm'])
        time.sleep(.25)
    import statistics
    base=[statistics.median(x) for x in zip(*idle)]
    if any(max(x)-min(x)>4 for x in zip(*idle)): raise RuntimeError(idle)
    print("baseline",base,flush=True)
    env=os.environ.copy()
    env["LD_LIBRARY_PATH"]=str(Path(mode).resolve())+":"+env['LD_LIBRARY_PATH']
    p=subprocess.Popen(['./cycle',rounds,mib],env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=(out/'stderr').open('w'),text=True)
    proc=Path(f'/proc/{p.pid}')
    started=(proc/'stat').read_text().split()[21]
    count=0
    try:
        for line in p.stdout:
            t=time.monotonic()
            fields=line.split()
            if not fields or fields[0] not in ('active','backed','sleep','verified'):
                record(dict(label='log',line=line))
                continue
            phase=fields[0]
            i=int(fields[1])
            def capture(label):
                r=sample(label,t)
                r.update(i=i,line=line.strip(),delta=sum(r['hbm'])-sum(base))
                r['rss_kib']=int((proc/'status').read_text().split('VmRSS:')[1].split()[0])
                r['fds']=len(list((proc/'fd').iterdir()))
                assert (proc/'stat').read_text().split()[21]==started
                record(r)
                return r
            if phase=='verified':
                count+=1
                record(dict(i=i,label=phase,line=line.strip()))
                continue
            r=capture(phase)
            if phase=='active' and os.getenv('FENCE'):
                while r["delta"] < int(mib)-4:
                    if time.monotonic()-t > 5: raise RuntimeError('stale active HBM',r)
                    time.sleep(.05)
                    r=capture("active_confirm")
            if phase=='sleep':
                if os.getenv('FENCE'):
                    low=0
                    while low<2:
                        if time.monotonic()-t>8: raise RuntimeError('release timeout',r)
                        time.sleep(.075)
                        r=capture("draining")
                        low=low+1 if not any(r['procs']) and sum(max(x-b,0) for x,b in zip(r['hbm'],base))<=10 else 0
                    r=capture("return")
                    t=time.monotonic()
                readings=[r['delta']]
                if i==1 or os.getenv('ALL_DELAYS'):
                    for delay in [.1,.25,.5,1,2,3,10]:
                        time.sleep(max(0,t+delay-time.monotonic()))
                        readings.append(capture('sleep+'+str(delay))['delta'])
                print(line.strip(),readings,flush=True)
            p.stdin.write('g')
            p.stdin.flush()
        rc=p.wait()
        print("exit",rc,"verified",count,flush=True)
        if rc or count!=int(rounds):raise RuntimeError(rc,count)
    finally:
        if p.poll() is None:
            p.stdin.close()
            try:p.wait(timeout=10)
            except subprocess.TimeoutExpired:p.kill();p.wait()
        time.sleep(2)
        record(sample('end'))

if __name__=='__main__':
    run(*sys.argv[1:4],Path('results')/sys.argv[4])

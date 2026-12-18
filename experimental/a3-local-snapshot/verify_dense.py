import json
import time
import subprocess
import sys,os
import urllib.request
import urllib.error
from pathlib import Path
from measure import sample

out=Path("results")/sys.argv[1]
base=json.loads((out/'baseline.json').read_text())
first=int(sys.argv[3]) if len(sys.argv)>3 else 0
trace_name='switches.jsonl' if os.getenv('SWITCH_TEST')=='1' else ('trace.jsonl' if first==0 else f'trace-{first}.jsonl')
log=(out/trace_name).open('x',buffering=1)
def emit(**kw):
    print(json.dumps(kw,ensure_ascii=False),file=log)
def call(path,payload=None):
    t=time.monotonic()
    req=urllib.request.Request('http://127.0.0.1:38612'+path,
        data=None if payload is None else json.dumps(payload).encode(),
        headers={'Content-Type':'application/json'})
    try:
        with urllib.request.urlopen(req,timeout=180) as r:
            raw=r.read()
    except urllib.error.HTTPError as e:
        emit(path=path,error=e.read().decode())
        raise
    ms=round((time.monotonic()-t)*1000,3)
    obj=json.loads(raw or b'{}')
    emit(i=i,path=path,ms=ms,data=obj)
    print(path,ms,flush=True)
    return obj
def read(label):
    r=sample(label)
    card=[max(v-b,0) for v,b in zip(r['hbm'],base)]
    delta=max(sum(card[j:j+2]) for j in range(0,len(card),2))
    emit(**r,i=i,delta=delta)
    print(label,delta,flush=True)
    if label in ('return','after3','after10'):
        assert delta<=10 and not any(r['procs']),r
def predict():
    results=[]
    for prompt in ['The capital of France is','中国的首都是','1, 2, 3, 4, 5, 6,','The first five prime numbers are']:
        c=call('/v1/completions',dict(model=os.getenv('MODEL','dense'),prompt=prompt,seed=42,temperature=0,
            max_tokens=12,ignore_eos=True,return_token_ids=True,logprobs=3))['choices'][0]
        assert len(c['token_ids'])==len(c['logprobs']['token_logprobs'])==12
        results.append((c['text'],c['token_ids'],c['logprobs']['token_logprobs'],c['logprobs']['top_logprobs']))
    return results
def proof(tag):
    call('/collective_rpc',{'method':'fingerprint_weights','args':[tag,i]})
    records=[json.loads(f.read_text()) for f in sorted(out.glob(f'proof-{i}-{tag}-*.json'))]
    assert len(records)==int(os.getenv('WIDTH','1')) and all(r['size']>0 for r in records)
    return records
if __name__=='__main__':
    i=first
    if first:
        original=[json.loads(f.read_text()) for f in sorted(out.glob('proof-0-baseline-*.json'))]
        assert len(original)==int(os.getenv('WIDTH','1'))
        gold=[]
        for line in (out/'trace.jsonl').read_text().splitlines():
            row=json.loads(line)
            if row['i']==0 and row.get('path')=='/v1/completions':
                c=row['data']['choices'][0]
                gold.append((c['text'],c['token_ids'],c['logprobs']['token_logprobs'],c['logprobs']['top_logprobs']))
        assert len(gold)==4 and predict()==gold
    else:
        gold=predict()
        original=proof('baseline')
    for i in range(first+1,int(sys.argv[2])+1):
        mark=proof('mark')
        assert all(a['sha256']!=b['sha256'] for a,b in zip(mark,original))
        read('active')
        call('/sleep?level=1',{})
        ready=time.monotonic()
        read('return')
        assert call('/is_sleeping')['is_sleeping']
        for delay in (3,10):
            time.sleep(max(0,ready+delay-time.monotonic()))
            read(f'after{delay}')
        if i==1 and os.getenv("LOAN_WIDTH"):
            width=int(os.environ["LOAN_WIDTH"])
            assert width==int(os.environ['WIDTH'])==4
            assert not os.getenv("LD_PRELOAD")
            for directory in os.environ['LD_LIBRARY_PATH'].split(':'):
                if directory:
                    assert not Path(directory).resolve().is_relative_to(Path.cwd().resolve())
            ranks=[]
            start=time.monotonic()
            try:
                for device in range(width):
                    with (out/f'trainer-{device}.log').open('x') as f:
                        env=dict(os.environ,LOAN_GROUP=str(out),BORROW_DEVICE=str(device),OMP_NUM_THREADS='2')
                        ranks.append(subprocess.Popen(['python3','-u','probes/borrow.py'],env=env,stdout=f,stderr=subprocess.STDOUT))
                while any(p.poll() is None for p in ranks):
                    read('borrow')
                    if time.monotonic()-start>270 or any(p.returncode not in (0,None) for p in ranks):
                        raise RuntimeError('training borrower failed')
                    time.sleep(.3)
                assert all(p.returncode==0 for p in ranks)
            finally:
                for p in ranks:
                    if p.poll() is None:
                        p.kill()
                    p.wait()
            consecutive=0
            while consecutive<3:
                r=sample('reclaim')
                delta=sum(max(v-b,0) for v,b in zip(r['hbm'],base))
                emit(**r,i=i,delta=delta)
                consecutive=consecutive+1 if delta<=10 and not any(r['procs']) else 0
                if time.monotonic()-start>310:raise TimeoutError('reclaim')
                time.sleep(.2)
        if i==4 and os.getenv('MODEL','dense')=='dense':
            with (out/'trainer.log').open('x') as f:
                proc=subprocess.Popen(['python3','-u','probes/borrow.py'],stdout=f,stderr=subprocess.STDOUT)
                start=time.monotonic()
                try:
                    while proc.poll() is None:
                        read('borrow')
                        if time.monotonic()-start>240: raise TimeoutError('borrow')
                        time.sleep(.25)
                finally:
                    if proc.poll() is None:proc.kill(); proc.wait()
                assert proc.returncode==0
            count=0
            while count<3:
                r=sample('reclaim')
                delta=sum(max(v-b,0) for v,b in zip(r['hbm'],base))
                emit(**r,i=i,delta=delta)
                count=count+1 if delta<=10 and not any(r['procs']) else 0
                if time.monotonic()-start>265: raise TimeoutError('reclaim')
                time.sleep(.15)
        call('/wake_up',{})
        read('wake')
        assert not call('/is_sleeping')['is_sleeping']
        assert proof('check')==mark
        assert proof('baseline')==original
        assert predict()==gold
        emit(i=i,verified=True)
        print('verified',i,flush=True)

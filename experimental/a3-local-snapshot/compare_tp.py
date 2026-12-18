"""Follow the same fixed workload as the three reference arms, after the fingerprint test."""
import os, sys, time, math, json
from pathlib import Path
os.environ["SWITCH_TEST"]="1"
import verify_dense as client


def run():
    root=client.out
    initial={r["identity"][0]:r["identity"][1] for r in
             (json.loads(p.read_text()) for p in root.glob("proof-0-baseline-*.json"))}
    assert len(initial)==4 and client.first>0

    def measure(tag):
        client.read(tag)
        ids={pid: Path(f"/proc/{pid}/stat").read_text().split()[21] for pid in initial}
        assert ids==initial
        host={}
        for pid in ids:
            proc=Path(f"/proc/{pid}")
            rss=next(int(s.split()[1]) for s in (proc/'status').read_text().splitlines() if s.startswith('VmRSS:'))
            host[pid]=dict(rss_kib=rss,fds=len(list((proc/'fd').iterdir())))
        client.emit(i=client.i,workers=ids,stage=tag,host=host)

    def infer():
        row=client.call('/v1/completions',dict(model='dsv4',prompt='The capital of France is',
            temperature=0,seed=42,logprobs=1,max_tokens=24,ignore_eos=True,return_token_ids=True))
        c=row['choices'][0]
        ids,lp=c['token_ids'],c['logprobs']['token_logprobs']
        assert len(ids)==len(lp)==row['usage']['completion_tokens']==24 and all(map(math.isfinite,lp))
        return c['text'],ids,lp

    client.i=client.first
    measure('active')
    gold=infer()
    assert infer()==gold
    for index in range(client.first+1,client.first+1+int(sys.argv[2])):
        client.i=index
        assert client.call('/sleep?level=1',{})['status']=='sleeping'
        ready=time.monotonic()
        for delay,label in [(0,'return'),(3,'after3'),(10,'after10')]:
            time.sleep(max(0,ready+delay-time.monotonic()))
            measure(label)
            assert client.call('/is_sleeping')['is_sleeping']
        assert client.call('/wake_up',{})['status']=='awake'
        assert infer()==gold and infer()==gold
        assert not client.call('/is_sleeping')['is_sleeping']
        measure('wake')
        client.emit(i=index,verified=True)
        print('verified',index,flush=True)
    final=client.proof('baseline')
    assert final==[json.loads(f.read_text()) for f in sorted(root.glob("proof-0-baseline-*.json"))]


if __name__=="__main__":
    if not __debug__ or os.environ.get('CARDS')!='2,3' or os.environ.get('WIDTH')!='4':
        raise RuntimeError("requires TP4 on physical cards 2 and 3 with assertions")
    run()

"""Audit staged native TP4 with four independent training borrowers."""
import sys
from pathlib import Path
import json
import re
import statistics
from report_service import rows,signature


def audit(d):
    if not __debug__:
        raise RuntimeError("requires assertions")
    gate=rows(d/'gate.jsonl')
    baseline=json.loads((d/'baseline.json').read_text())
    idle=[r for r in gate if r['label']=='idle']
    assert len(idle)==6 and not any(any(r['procs']) for r in idle)
    assert baseline==[statistics.median(v) for v in zip(*(r['hbm'] for r in idle))]
    trace=rows(d/'trace.jsonl')
    assert trace[-1]==dict(i=1,verified=True)
    assert not any('error' in x for x in trace)
    def proof(i,tag):
        return [json.loads(p.read_text()) for p in sorted(d.glob(f'proof-{i}-{tag}-*.json'))]
    before=proof(0,'baseline')
    mark=proof(1,'mark')
    assert len(before)==len(mark)==4 and before==proof(1,'baseline') and mark==proof(1,'check')
    for a,b in zip(before,mark):
        assert a!=b and dict(b,sha256=a['sha256'])==a
    predictions=[signature(r) for r in trace if r.get('path')=='/v1/completions']
    assert len(predictions)==8 and predictions[:4]==predictions[4:]
    server=(d/'server.log').read_text()
    images={int(pid):int(image) for pid,image in re.findall(
        r'Snapshot detached pid=(\d+) sequence=1 image_bytes=(\d+) discarded_bytes=0',server)}
    assert set(images)=={r['identity'][0] for r in before}
    ms={r['path']:r['ms'] for r in trace if r.get('path') in ('/sleep?level=1','/wake_up')}
    assert len(ms)==2
    def card(r):
        assert len(r['hbm'])==len(r['procs'])==len(baseline)==4
        return [sum(max(0,r['hbm'][j]-baseline[j]) for j in (k,k+1)) for k in (0,2)]
    def sample(tag):
        obs,=[r for r in trace if r.get('label')==tag]
        return obs
    snapshots={}
    for label in ('return','after3','after10'):
        r=sample(label)
        assert max(card(r))<=10 and not any(r['procs'])
        snapshots[label]=card(r)
    loans=[]
    for i in range(4):
        lines=(d/f'trainer-{i}.log').read_text().splitlines()
        args,=[l.split()[1:] for l in lines if l.startswith('LOAN ')]
        pid,free,allocated,left=map(int,args[:4])
        assert f'LOAN_VERIFIED {allocated}' in lines and 0<=float(args[5])<float(args[4])
        loans.append(dict(pid=pid,free=free,allocated=allocated,left=left,loss=list(map(float,args[4:]))))
    assert len({r['pid'] for r in loans})==4 and all(r['pid'] not in images for r in loans)
    timeline=[r for r in trace if r.get('label')=='borrow']
    assert any(all(any(pid==loans[i]['pid'] for pid,_ in ps) for i,ps in enumerate(r['procs'])) for r in timeline)
    peak=max(timeline,key=lambda r:sum(card(r)))
    reclaimed=[r for r in trace if r.get('label')=='reclaim']
    assert len(reclaimed)>=3 and all(max(card(r))<=10 and not any(r['procs']) for r in reclaimed[-3:])
    active=sample('active')
    totals=sum(r['allocated'] for r in loans)
    result=dict(mtp="SpeculativeConfig(method='mtp'" in server,workers=[r['identity'] for r in before],
        storage_bytes=sum(r['size'] for r in before),image_mib=sum(images.values())/2**20,ms=ms,
        active_mib=card(active),asleep_mib=snapshots,borrowers=loans,loan_peak_mib=card(peak),
        total_allocated_mib=totals,above_pre_sleep_free_mib=totals-sum(65536-h for h in active['hbm']),
        reclaimed_mib=card(reclaimed[-1]),wake_mib=card(sample('wake')))
    (d/'borrow.json').write_text(json.dumps(result,indent=2)+'\n')
    return result


if __name__=='__main__':
    print(json.dumps(audit(Path(sys.argv[1]))))

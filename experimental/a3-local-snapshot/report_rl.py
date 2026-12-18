"""Recompute the staged, single-worker RL experiment from the retained raw files."""
from pathlib import Path
import sys
import json
import statistics
import re
from report_service import rows, signature


def audit(d):
    if not __debug__:
        raise RuntimeError('verification requires assertions')
    gate = rows(d/'gate.jsonl')
    idle = [r for r in gate if r['label']=='idle']
    assert len(idle)==6 and not any(any(r['procs']) for r in idle)
    base = [statistics.median(v) for v in zip(*(r['hbm'] for r in idle))]
    assert len(base)==2 and base==json.loads((d/'baseline.json').read_text())
    if (d/'snapshot-0.jsonl').exists():
        events = rows(d/'snapshot-0.jsonl')
    else:
        events=[]
        for pid,seq,image,discard in re.findall(
                r'Snapshot detached pid=(\d+) sequence=(\d+) image_bytes=(\d+) discarded_bytes=(\d+)',
                (d/'server.log').read_text()):
            assert int(seq)==len(events)+1
            events.append(dict(pid=int(pid),stats=dict(image=int(image),discarded_bytes=int(discard))))
        if (d/'trace-5.jsonl').exists():
            assert (d/'trace-4.jsonl').exists() and len(events)>=5
            events=events[:5]  # stress_dense.py is audited independently by report_stress.py
        assert len(events)==4 + int((d/'trace-4.jsonl').exists())
    detailed=len(events)==16
    raw = rows(d/'trace.jsonl')
    assert (detailed or len(events) in (4,5)) and all('error' not in r for r in raw)

    def proof(i,tag):
        return json.loads((d/f'proof-{i}-{tag}-0-0.json').read_text())

    def outputs(i):
        ret = [signature(r) for r in raw if r['i']==i and r.get('path')=='/v1/completions']
        assert len(ret)==4
        return ret

    gold, updated = proof(0,'baseline'), proof(0,'mark')
    assert updated==proof(0,'check') and updated!=gold
    assert dict(updated,sha256=gold['sha256'])==gold
    result=[]
    for i,level in enumerate((1,2,1,2),1):
        group=[r for r in raw if r['i']==i]
        assert group[-1]==dict(i=i,level=level,verified=True)
        calls={r['path']:r for r in group if 'path' in r}
        assert [r['data']['is_sleeping'] for r in group if r.get('path')=='/is_sleeping']==[True,True,False]
        assert calls['/wake_up?tags=weights']['data']['status']=='sleeping'
        assert calls['/wake_up?tags=kv_cache']['data']['status']=='awake'
        rpc=[r for r in group if r.get('path')=='/collective_rpc' and r['data']['results']==[None]]
        assert len(rpc)==level-1
        expected=updated if i in (2,3) else gold
        assert expected==proof(i,'reloaded')==proof(i,'baseline')
        assert outputs(i)==outputs(2 if i==3 else 0 if i!=2 else 2)
        obs=[r for r in group if 'hbm' in r]
        assert [r['label'] for r in obs]==['active','return','after3','after10','weights','wake']
        for r in obs:
            assert len(r['hbm'])==2 and r['delta']==sum(max(0,v-b) for v,b in zip(r['hbm'],base))
        assert all(r['delta']<=10 and not any(r['procs']) for r in obs[1:4])
        assert obs[4]['delta']<obs[5]['delta']
        phase=events[(i-1)*4:i*4] if detailed else [events[i-1]]
        assert not detailed or [r['stage'] for r in phase]==['active','closed','return','wake']
        assert all(r['pid']==gold['identity'][0] for r in phase)
        stats=phase[2 if detailed else 0]['stats']
        assert stats.get('discarded_bytes',0)==(level-1)*gold['size']
        assert stats['image']+stats.get('discarded_bytes',0)==events[2 if detailed else 0]['stats']['image']
        result.append(dict(i=i,level=level,image_bytes=stats['image'],hbm_mib=[r['delta'] for r in obs],
                           sleep_ms=calls[f'/sleep?level={level}']['ms'],
                           weights_ms=calls['/wake_up?tags=weights']['ms'],
                           reload_ms=sum(r['ms'] for r in rpc),kv_ms=calls['/wake_up?tags=kv_cache']['ms']))
    report=dict(original=gold,updated=updated,output_changed=outputs(2)!=outputs(0),rounds=result)
    if (d/'recheck-v1').is_file():
        for i in range(1,len(events)+1):
            recall=[r for r in gate if r['label']==f'recall{i}']
            assert len(recall)>=2 and (d/f'returned-{i}').is_file()
            for r in recall[-2:]:
                assert len(r['hbm'])==2 and not any(r['procs'])
                assert sum(max(0,v-b) for v,b in zip(r['hbm'],base))<=10
        if len(events)==5:
            extra=rows(d/'trace-4.jsonl')
            assert extra[-1]==dict(i=5,verified=True)
            assert proof(5,'baseline')==gold
            assert events[-1]==events[0]
            assert [signature(r) for r in extra if r.get('path')=='/v1/completions']==outputs(0)*2
            info,=[r for r in extra if 'blocked' in r]
            busy=[r for r in recall if any(p==info['borrower'] for p,_ in r['procs'][0])]
            assert len(busy)>=info['blocked']>=2 and all(sum(map(len,r['procs']))==1 for r in busy)
            assert f"verified {info['borrower']} 536870912" in (d/'holder.log').read_text()
            report['early_recall']=dict(blocked_samples=len(busy),
                time_ms=next(r['ms'] for r in extra if r.get('path')=='/wake_up'))
    (d/'report.json').write_text(json.dumps(report,indent=2)+'\n')
    return report


if __name__=='__main__':
    print(json.dumps(audit(Path(sys.argv[1]))))

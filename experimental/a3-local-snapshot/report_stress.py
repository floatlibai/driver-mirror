"""Audit repeated dense service restores in the original process after the RL run."""
from collections import defaultdict
import json
from pathlib import Path
import re
import sys

from metrics import stats
from report_service import rows, signature
from report_rl import audit as verify_rl


def audit(root, count=100):
    report = verify_rl(root)
    assert 'early_recall' in report
    pid = report['original']['identity'][0]
    base = json.loads((root/'baseline.json').read_text())
    gate = rows(root/'gate.jsonl')
    data = rows(root/'trace-5.jsonl')
    expected = [signature(r) for r in rows(root/'trace.jsonl')
                if r['i']==0 and r.get('path')=='/v1/completions']
    assert all('error' not in r for r in data)
    assert set(r['i'] for r in data)==set(range(5,count+6))
    assert [signature(r) for r in data if r.get('i')==5]==expected
    images = re.findall(r'Snapshot detached pid=(\d+) sequence=(\d+) image_bytes=(\d+) discarded_bytes=(\d+)',
                        (root/'server.log').read_text())
    assert len(images)==count+5
    times, mem, proc, host = [defaultdict(list) for _ in range(4)]

    def delta(r):
        assert len(r['hbm'])==len(r['procs'])==len(base)==2
        return sum(max(0,a-b) for a,b in zip(r['hbm'],base))

    for step in range(1,count+1):
        i = step+5
        assert list(map(int, images[i-1]))==[pid,i,report['rounds'][0]['image_bytes'],0]
        records = [r for r in data if r['i']==i]
        assert records[-1]==dict(i=i,verified=True)
        assert [signature(r) for r in records if r.get('path')=='/v1/completions']==expected
        assert [r['data']['is_sleeping'] for r in records if r.get('path')=='/is_sleeping']==[True,False]
        assert json.loads((root/f'proof-{i}-baseline-0-0.json').read_text())==report['original']
        for key,path in [('sleep','/sleep?level=1'),('wake','/wake_up')]:
            ms, = [r['ms'] for r in records if r.get('path')==path]
            times[key].append(ms)
        times['total'].append(times['sleep'][-1]+times['wake'][-1])
        for k in ('close','recall'):
            subset = [r for r in gate if r['label']==k+str(i)]
            assert len(subset)>=2 and all(not any(r['procs']) and delta(r)<=10 for r in subset[-2:])
            if k=='close':
                mem['first_close'].append(delta(subset[0]))
            assert (root/f'returned-{i}').is_file()
        delays = ['after3','after10'] if step in (1,count//2,count) else []
        for key in ['active','return',*delays,'wake']:
            obs, = [r for r in records if r.get('label')==key]
            assert delta(obs)==obs['delta']
            mem[key].append(obs['delta'])
            proc[key].append(sum(size for die in obs['procs'] for _,size in die)/2**20)
            if key not in ('active','wake'):
                assert obs['delta']<=10 and not any(obs['procs'])
            m, = [r for r in records if r.get('host')==key]
            host[key+'_rss_mib'].append(m['rss_kib']/1024)
            host[key+'_fds'].append(m['fds'])
        host['rss_delta_mib'].append(host['return_rss_mib'][-1]-host['active_rss_mib'][-1])

    def summary(values):
        return {k:stats(v) for k,v in values.items()}

    wake = host['wake_rss_mib']
    return dict(cycles=count,worker=report['original']['identity'],elapsed_ms=summary(times),
                per_card_mib=summary(mem),process_mib=summary(proc),host=summary(host),
                wake_rss_first_last=[wake[0],wake[-1]],wake_rss_first10=stats(wake[:10]),
                wake_rss_last10=stats(wake[-10:]),peak_mib=max(max(v) for v in mem.values()))


if __name__=='__main__':
    root=Path(sys.argv[1])
    result=audit(root, int(sys.argv[2]) if len(sys.argv)>2 else 100)
    (root/'stress.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result))

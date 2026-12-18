"""Audit raw service traces, checkpoint fingerprints and physical HBM observations."""
from collections import defaultdict
import json
from pathlib import Path
import statistics
import re
import sys
from metrics import stats


def rows(path):
    return [json.loads(x) for x in path.read_text().splitlines()]


def signature(row):
    c = row['data']['choices'][0]
    lp = c['logprobs']
    assert len(c['token_ids']) == len(lp['token_logprobs']) == len(lp['top_logprobs']) == 12
    return c['text'], c['token_ids'], lp['token_logprobs'], lp['top_logprobs']


def audit(d):
    if not __debug__:
        raise RuntimeError('verification requires assertions')
    traces = [d/'trace.jsonl'] + sorted(d.glob('trace-*.jsonl'), key=lambda f: int(f.stem.split('-')[1]))
    gate = rows(d/'gate.jsonl')
    idle = [x['hbm'] for x in gate if x['label'] == 'idle']
    base = json.loads((d/'baseline.json').read_text())
    assert len(idle) == 6 and len(base)%2 == 0
    assert base == [statistics.median(v) for v in zip(*idle)]
    assert all(max(v)-min(v)<=4 for v in zip(*idle))
    assert not any(any(r['procs']) for r in gate if r['label']=='idle')

    def deltas(r):
        assert len(r['procs']) == len(r['hbm']) == len(base)
        v = [max(0, x-y) for x,y in zip(r['hbm'], base)]
        return [a+b for a,b in zip(v[::2],v[1::2])]

    def proof(i, phase):
        return [json.loads(f.read_text()) for f in sorted(d.glob(f'proof-{i}-{phase}-*.json'))]

    ref = proof(0,'baseline')
    workers = [rows(f) for f in sorted(d.glob('snapshot-*.jsonl'))]
    native_events = defaultdict(dict)
    if not workers:
        for pid,seq,image,discard in re.findall(
                r"Snapshot detached pid=(\d+) sequence=(\d+) image_bytes=(\d+) discarded_bytes=(\d+)",
                (d/"server.log").read_text()):
            assert int(pid) not in native_events[int(seq)] and int(discard)==0
            native_events[int(seq)][int(pid)]=int(image)
        assert len(ref)>0 and native_events
    else:
        assert len(workers) == len(ref) > 0
    assert len({tuple(v['identity']) for v in ref}) == len(ref)
    assert not workers or {x['pid'] for w in workers for x in w} == {v['identity'][0] for v in ref}
    rounds = defaultdict(list)
    extra = []
    gold = None
    for path in traces:
        data = rows(path)
        initial = data[0]['i']
        first = [signature(r) for r in data if r.get('path')=='/v1/completions' and r.get('i')==initial]
        if gold is None:
            gold = first
        assert first == gold and len(first)==4
        for r in data:
            if r.get('i', initial)>initial:
                rounds[r['i']].append(r)
            elif 'error' in r:
                extra.append(r)
    elapsed, hbm, proc, host, critical = [defaultdict(list) for _ in range(5)]
    incomplete = []
    accepted = []
    for i, records in sorted(rounds.items()):
        if not records[-1].get('verified'):
            incomplete.append(i)
            continue
        mark = proof(i, 'mark')
        assert proof(i, 'baseline') == ref and proof(i, 'check') == mark and len(mark) == len(ref)
        for before, after in zip(ref,mark):
            assert before['sha256'] != after['sha256'] and before['size']>0
            assert dict(before,sha256=after['sha256'])==after
        assert [signature(r) for r in records if r.get('path')=='/v1/completions']==gold
        assert [r['data']['is_sleeping'] for r in records if r.get('path')=='/is_sleeping']==[True,False]
        for k,p in [('sleep','/sleep?level=1'),('wake','/wake_up')]:
            ms, = [r['ms'] for r in records if r.get('path') == p]
            elapsed[k].append(ms)
        elapsed['total'].append(round(elapsed['sleep'][-1]+elapsed['wake'][-1],3))
        close = [r for r in gate if r['label']==f'close{i}']
        assert len(close)>=2
        assert all(max(deltas(r))<=10 and not any(r['procs']) for r in close[-2:])
        if (d/'recheck-v1').is_file() and (d/'participant-0').exists():
            recalled=[r for r in gate if r['label']==f'recall{i}']
            assert len(recalled)>=2 and (d/f'returned-{i}').is_file()
            assert all(max(deltas(r))<=10 and not any(r['procs']) for r in recalled[-2:])
            assert close[-1]['timestamp'] < recalled[0]['timestamp']
            hbm['recalled'].extend(deltas(recalled[-1]))
        hbm['first_after_all_close'].extend(deltas(close[0]))
        for key in ('active','return','after3','after10','wake'):
            row, = [r for r in records if r.get('label')==key]
            values = deltas(row)
            assert max(values)==row['delta']
            if key in ('return','after3','after10'):
                assert max(values)<=10 and not any(row['procs'])
            hbm[key].extend(values)
            proc[key].append(sum(v for die in row['procs'] for _,v in die)/2**20)
        for row in records:
            if row.get('label') in ('borrow','reclaim'):
                hbm[row['label']].extend(deltas(row))
        if not workers:
            assert set(native_events[i])=={v['identity'][0] for v in ref}
            host['image_mib'].append(sum(native_events[i].values())/2**20)
            accepted.append(i)
            continue
        stage = defaultdict(list)
        phases = defaultdict(list)
        for w in workers:
            events = w[4*(i-1):4*i]
            assert [r['stage'] for r in events]==['active','closed','return','wake']
            assert all(r['pid']==w[0]['pid'] for r in events)
            for ev in events:
                stage[ev['stage']].append(ev)
                if ev['stage'] in ('closed','wake'):
                    for k,v in ev['stats'].items():
                        if isinstance(v,list):
                            assert v[0]==0
                            phases[k].append(v[1]*1000)
        for k,v in phases.items():
            assert len(v)==len(workers)
            critical[k].append(max(v))
        host['image_mib'].append(sum(r['stats']['image'] for r in stage['closed'])/2**20)
        for k in ('active','return','wake'):
            host[k+'_rss_mib'].append(sum(int(r['rss']) for r in stage[k])/1024)
            host[k+'_fds'].append(sum(r['fds'] for r in stage[k]))
        host['rss_growth_mib'].append(host['return_rss_mib'][-1]-host['active_rss_mib'][-1])
        elapsed['gate'].append(1000*(max(r['time'] for r in stage['return'])-max(r['time'] for r in stage['closed'])))
        accepted.append(i)
    assert accepted == list(range(1,len(accepted)+1))
    def summarize(m):
        return {k:stats(v) for k,v in m.items()}
    return dict(verified=len(accepted),incomplete=incomplete,errors=extra,idle_mib=base,
                workers=[r['identity'] for r in ref],storages=sum(x['count'] for x in ref),
                weight_bytes=sum(x['size'] for x in ref),elapsed_ms=summarize(elapsed),
                slowest_rank_ms=summarize(critical),per_card_mib=summarize(hbm),
                total_process_mib=summarize(proc),host=summarize(host))


if __name__=='__main__':
    for directory in sys.argv[1:]:
        report=audit(Path(directory))
        print(json.dumps(report,indent=2))
        if report['incomplete'] or report['errors'] or not report['verified']:
            raise SystemExit(1)

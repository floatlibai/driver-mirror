"""Audit graph-first two-rank test and host/physical memory drift."""
import json
from pathlib import Path
import statistics
import sys
from metrics import stats
from report_service import rows


def audit(d, count, short=False):
    if not __debug__:
        raise RuntimeError("requires assertions")
    data = rows(d / 'events.jsonl')
    idle = [r for r in data if r['label']=='idle']
    assert len(idle)==4 and not any(any(x['procs']) for x in idle)
    base = [statistics.median(v) for v in zip(*(r['hbm'] for r in idle))]
    assert len(base)==2 and data[-1]['label']=='end' and not any(data[-1]['procs'])
    assert (d.parents[1]/(d.name+'.log')).read_text().strip()=='exits [0, 0]'
    result = dict(idle_mib=base, cycles=count, ranks=[])
    windows=[]
    for rank in [0,1]:
        lines = (d / f'{rank}.log').read_text().splitlines()
        errors=[s for s in lines if '[ERROR]' in s and 'THE ABOVE AND THIS ERROR LOG CAN BE IGNORED.' not in s]
        # Preserve all failures separately from mathematical replay correctness.
        (d/f'{rank}.errors.log').write_text(''.join(s+'\n' for s in errors))
        tokens = [s.split() for s in lines if s.startswith('PROBE ')]
        def records(k):
            return [s[2:] for s in tokens if s[1]==k]
        assert records('done')==[[str(rank)]]
        ops = records('collective')
        pid, ptr = ops[0][1],ops[0][3]
        assert ops==[[str(rank),pid,str(i),ptr,str(float(20*i+3))] for i in range(count+1)]
        assert records('replay')==[[str(rank),str(i),ptr] for i in range(count+1)]
        assert [s[1] for s in tokens if s[1] in ('collective','replay')]==['collective','replay']+['replay','collective']*count
        sleeps, wakes=records('detached'),records('restored')
        assert [int(s[0]) for s in sleeps]==[int(w[0]) for w in wakes]==list(range(1,count+1))
        windows.append([float(s[1]) for s in sleeps])
        rss=[int(w[4])/1024 for w in wakes]
        fds=[int(w[3]) for w in wakes]
        result['ranks'].append(dict(pid=int(pid),va=ptr,errors=len(errors),detached_ms=stats([float(s[2])*1000 for s in sleeps]),
            restored_ms=stats([float(w[2])*1000 for w in wakes]),fds=stats(fds),rss_mib=stats(rss),
            rss_first=rss[0],rss_last=rss[-1],rss_last20=stats(rss[-20:]),
            image_mib=stats([int(s[1])/2**20 for s in records('asleep')])))
    def delta(r):
        return sum(max(0,v-b) for v,b in zip(r['hbm'],base))
    after=[]
    third=[]
    tenth=[]
    for times in zip(*windows):
        def at(t):
            samples=[r for r in data if t<=r['timestamp']-max(times)<t+.36]
            assert samples and not any(samples[0]['procs'])
            return delta(samples[0])
        if short:
            after.append(at(.42))
            if len(after) in (1,count//2,count):
                third.append(at(3))
                tenth.append(at(10))
            continue
        samples=[r for r in data if 3<=r['timestamp']-max(times)<3.95]
        assert samples and not any(samples[0]['procs'])
        after.append(delta(samples[0]))
    if short:
        result.update(physical_after420ms_mib=stats(after),physical_after3_mib=stats(third),
                      physical_after10_mib=stats(tenth))
    else:
        result.update(physical_after3_mib=stats(after))
    result.update(physical_peak_mib=max(map(delta,data)),over10=sum(v>10 for v in after+third+tenth))
    (d/'report.json').write_text(json.dumps(result,indent=2)+'\n')
    return result


if __name__=='__main__':
    print(json.dumps(audit(Path(sys.argv[1]),int(sys.argv[2]),'--short' in sys.argv[3:])))

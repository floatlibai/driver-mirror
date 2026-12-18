"""Recompute metrics for monitor.py. Nearest rank p95, one observation per round."""
import math,statistics,sys,json
from pathlib import Path
def stats(xs):
    if not xs:return None
    return dict(n=len(xs),mean=round(statistics.mean(xs),3),p95=round(sorted(xs)[math.ceil(.95*len(xs))-1],3),max=round(max(xs),3),min=round(min(xs),3))
def compute(p):
    rows=[json.loads(s) for s in (p/'events.jsonl').read_text().splitlines()]
    def find(tag):return [r for r in rows if r['label']==tag]
    base=[statistics.median(x) for x in zip(*(v['hbm'] for v in find('idle')))]
    for v in rows:
        if 'delta' in v:assert v['delta']==sum(v['hbm'])-sum(base)
    def indexed(tag):return {r['i']:r for r in find(tag)}
    ident=indexed('identity')
    ok=indexed('verified')
    ready=indexed('return')
    image=indexed('image')
    active=indexed('active')
    assert len(set((v['start'],v['pid'],*v['line'].split()[-3:-1]) for v in ident.values()))==1
    for i in ok:assert ok[i]['line'].split()[-1]==ident[i]['line'].split()[-3]
    labels=['aclrtSnapShotProcessLock','aclrtSnapShotProcessBackup','halProcessResDetach','TsdClose','aclrtSnapShotProcessRestore','aclrtSnapShotProcessUnlock']
    if find("rtSnapShotProcessDetach"):labels[2:4]=["rtSnapShotProcessDetach"]
    def row(t,i):return values[t][i]['ms']
    values={t:indexed(t) for t in labels}
    sleep={i:sum(row(t,i) for t in labels[:-2])+v['relative_s']*1000 for i,v in ready.items()}
    wake={i:sum(row(t,i) for t in labels[-2:]) for i in ok}
    return dict(idle_mib=base,accepted=len(ok),unverified=sorted(set(ident)-set(ok)),exit=find('exit'),
        elapsed_ms=dict(sleep=stats(list(sleep.values())),wake=stats(list(wake.values())),total=stats([sleep[i]+wake[i] for i in ok]),
                        wait=stats([r['relative_s']*1000 for r in ready.values()]),**{t:stats([v['ms'] for v in values[t].values()]) for t in labels}),
        hbm_delta_mib={t:stats([r['delta'] for r in find(t)]) for t in ['active','closed','return','after3','after10','borrow']},
        host_image_mib=stats([r['bytes']/2**20 for r in image.values()]),
        rss_growth_mib=stats([(v['rss_kib']-active[i]['rss_kib'])/1024 for i,v in ready.items()]),
        active_fds=stats([r['fds'] for r in active.values()]),return_fds=stats([r['fds'] for r in ready.values()]),
        peak_sampled_delta_mib=max(r.get('delta',0) for r in rows),end=find('end'))
if __name__=='__main__':
    for p in sys.argv[1:]:
        print(json.dumps(compute(Path(p)),indent=2))

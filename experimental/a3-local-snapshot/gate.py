import json, statistics, os, time, sys
from pathlib import Path
from measure import sample

root = Path(sys.argv[1])
out = (root / 'gate.jsonl').open('x',buffering=1)
def read(label):
    row = sample(label)
    print(json.dumps(row),file=out)
    return row
idle = []
for _ in range(6):
    r = read('idle')
    assert not any(r['procs']) and max(r['hbm']) < 3300
    idle.append(r['hbm'])
    time.sleep(.15)
assert all(max(v)-min(v)<=4 for v in zip(*idle))
base = [statistics.median(v) for v in zip(*idle)]
(root/'baseline.json').write_text(json.dumps(base))
(root/'ok').touch()
if len(sys.argv)==2:sys.exit()
seq = 1
while (Path('/proc') / sys.argv[2]).exists():
    if not all((root / f'closed-{seq}-{r}').exists() for r in range(int(os.getenv('WIDTH','1')))):
        time.sleep(.02)
        continue
    consecutive = 0
    start = time.monotonic()
    while consecutive < 2:
        r = read('close'+str(seq))
        deltas = [max(0,x-b) for x,b in zip(r['hbm'],base)]
        used = max(sum(deltas[j:j+2]) for j in range(0,len(deltas),2))
        consecutive = consecutive+1 if used<=10 and not any(r['procs']) else 0
        if time.monotonic()-start>20: raise TimeoutError(r)
        if consecutive < 2: time.sleep(.075)
    (root / f'ready-{seq}').touch()
    seq += 1

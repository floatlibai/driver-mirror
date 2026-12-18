"""External DCMI observer. The scheduler still owns exclusivity and borrower fencing."""
import json
import os
from pathlib import Path
import statistics
import sys
import time


def wait_idle(read, base, label, timeout=20):
    consecutive = 0
    deadline = time.monotonic() + timeout
    while consecutive < 2:
        row = read(label)
        if len(row['hbm']) != len(base) or len(row['procs']) != len(base):
            raise RuntimeError("incomplete card accounting")
        deltas = [max(0, x-b) for x, b in zip(row['hbm'], base)]
        used = max(sum(deltas[j:j+2]) for j in range(0, len(deltas), 2))
        consecutive = consecutive + 1 if used <= 10 and not any(row['procs']) else 0
        if time.monotonic() >= deadline:
            raise TimeoutError(row)
        if consecutive < 2:
            time.sleep(.075)


def observe(root, parent, width):
    from measure import sample

    with (root / 'gate.jsonl').open('x', buffering=1) as out:
        def read(label):
            row = sample(label)
            print(json.dumps(row), file=out)
            return row

        idle = []
        for _ in range(6):
            row = read('idle')
            if (width <= 0 or not row['hbm'] or len(row['hbm']) % 2 or any(row['procs'])
                    or max(row['hbm']) >= 3300 or len(row['hbm']) != len(row['procs'])
                    or (idle and len(row['hbm']) != len(idle[0]))):
                raise RuntimeError("invalid or occupied physical card")
            idle.append(row['hbm'])
            time.sleep(.15)
        if any(max(v)-min(v) > 4 for v in zip(*idle)):
            raise RuntimeError("noisy baseline")
        base = [statistics.median(v) for v in zip(*idle)]
        (root/'baseline.json').write_text(json.dumps(base))
        (root/'recheck-v1').touch(exist_ok=False)
        (root/'ok').touch(exist_ok=False)
        if not parent:
            return
        seq = 1
        while True:
            for phase, label, signal in [('closed', 'close', 'ready'), ('recall', 'recall', 'returned')]:
                # Older benchmark adapters have no participant files.
                if phase == 'recall' and not (root/'participant-0').exists():
                    continue
                markers = [root/f'{phase}-{seq}-{rank}' for rank in range(width)]
                while not all(p.is_file() for p in markers):
                    if (root/'failed').exists() or not parent.exists():
                        return
                    time.sleep(.02)
                wait_idle(read, base, label+str(seq))
                (root/f'{signal}-{seq}').touch(exist_ok=False)
            seq += 1


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError("requires Python assertions")
    root = Path(sys.argv[1])
    parent = Path('/proc')/str(int(sys.argv[2])) if len(sys.argv) > 2 else None
    try:
        observe(root, parent, int(os.getenv('WIDTH', '1')))
    except Exception:
        (root/'failed').touch()
        raise

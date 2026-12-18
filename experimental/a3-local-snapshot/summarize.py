"""Recompute four-arm TP4 latency and physical HBM from a public cycle CSV."""
import csv
import json
import math
from pathlib import Path
import sys
from metrics import stats


def compare(file):
    with file.open() as source:
        rows = list(csv.DictReader(source))
    if len(rows) != 40:
        raise ValueError("expected 40 cycles")
    result = {}
    for name in ('native', 'rebuild', 'driver', 'snapshot'):
        arm = [r for r in rows if r['method'] == name]
        if sorted(int(r['cycle']) for r in arm) != list(range(1, 11)):
            raise ValueError(name)
        for r in arm:
            if not math.isclose(float(r['sleep_s']) + float(r['wake_s']), float(r['total_s'])):
                raise ValueError('total latency')
        entry = {k: stats([float(r[k]) for r in arm]) for k in ('sleep_s','wake_s','total_s')}
        count = 0
        for delay in (0, 3, 10):
            both = [float(r[f'card{card}_{delay}']) for r in arm for card in (2, 3)]
            if any(not math.isfinite(x) or x < 0 for x in both):
                raise ValueError('invalid HBM delta')
            entry[f'hbm{delay}_mib'] = stats(both)
            count += sum(x <= 10 for x in both)
        entry['within_10'] = count
        result[name] = entry
    return result


if __name__ == '__main__':
    print(json.dumps(compare(Path(sys.argv[1])), indent=2))

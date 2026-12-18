"""Cross-reference on-host DCMI, worker phases and raw time-stamped samples."""

import ast
import re
import sys
from collections import Counter
from pathlib import Path

base = Path(sys.argv[1])
lines = (base / "stress100.log").read_text().splitlines()
assert (base / "stress.status").read_text().strip() == "0"
assert "DATA PASS" in lines
rss = [
    int(line.split("VmRSS:")[1].split()[0])
    for line in lines
    if line.startswith("sample awake")
]
print("awake RSS KiB, first, last, min, max", rss[0], rss[-1], min(rss), max(rss))
for phase in ("ckpt_backup", "ckpt_release", "ckpt_restore", "ckpt_unlock"):
    values = sorted(
        float(line.split()[2]) for line in lines if line.startswith(phase + " 0 ")
    )
    assert len(values) == 100
    print(phase, "seconds P50 P95 max", values[49], values[94], values[-1])
idle = ast.literal_eval(
    re.search(r"^sample idle2 .*?({.*?})", "\n".join(lines), re.MULTILINE)[1]
)
stats = [
    ast.literal_eval(line) for line in (base / "monitor.log").read_text().splitlines()
]
windows = {}
for entry in (base / "samples.tsv").read_text().splitlines():
    name, t = entry.split()
    windows[name] = float(t)
deltas = []
pids = Counter()
covered = 0
for i in range(100):
    left = windows[f"sleep{i}-0.txt"]
    right = windows[f"sleep{i}-10.txt"]
    data = [row for row in stats if left <= row[0] <= right]
    if not data:
        continue
    covered += 1
    for t, a, b in data:
        assert not (a[1] or b[1] or a[3] or b[3])
        first = min(idle)
        delta = max(0, a[2] - idle[first]) + max(0, b[2] - idle[first + 1])
        if delta > 10:
            print("DCMI OVER", i, t, delta, a, b)
        deltas.append(delta)
        pids.update(pid for p in (a, b) for pid, _ in p[4])
print(
    "DCMI covered rounds",
    covered,
    "samples",
    len(deltas),
    "delta MiB",
    Counter(deltas),
    "pids",
    pids,
)
assert covered == 100
assert len(rss) == 100 and not pids and max(deltas) <= 10
assert stats[0][0] <= windows["idle0.txt"]

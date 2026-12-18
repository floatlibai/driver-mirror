"""Check measured HBM from raw npu-smi samples independently of the probe."""

import re
import sys
from collections import Counter
from pathlib import Path

base = Path(sys.argv[1])


def hbm(name, tag):
    path = base / name / (tag + ".txt")
    rows = [
        s.replace("/", " / ").split()
        for s in path.read_text().splitlines()
        if "0000:" in s
    ]
    values = {int(row[2]): int(row[-4]) for row in rows}
    assert (
        len(values) == 2 and min(values) % 2 == 0 and max(values) == min(values) + 1
    ), path
    return values


def audit(name, die, rounds, mixed=False):
    lines = (base / (name + ".log")).read_text().splitlines()
    assert lines[-1] == "exit 0"
    assert ("MIXED PASS" if mixed else "DATA PASS") in lines
    ids = set(
        re.findall(r"^sample \S+ (\(\d+, '\d+'\))", "\n".join(lines), re.MULTILINE)
    )
    assert len(ids) == 1
    print(name, "pid/start", ids.pop(), "baseline", hbm(name, "idle2"))
    if mixed:
        hashes = [s.split()[2:] for s in lines if s.startswith("verified ")]
        assert len(hashes) == rounds and all(a == b for a, b in hashes)
    else:
        before = [s.split()[1] for s in lines if s.startswith("before ")]
        after = [s.split()[1:] for s in lines if s.startswith("after ")]
        addr = next(s.split()[1] for s in lines if s.startswith("addr "))
        assert len(set(before)) == rounds and [(v, addr) for v in before] == [
            tuple(x) for x in after
        ]
    assert len([s for s in lines if s.startswith("ckpt_restore 0 ")]) == rounds
    assert len([s for s in lines if s.startswith("ckpt_release 0 ")]) == rounds
    idle = hbm(name, "idle2")
    deltas = []
    for i in range(rounds):
        for t in [0, 3, 10]:
            tag = f"sleep{i + int(mixed)}-{t}"
            cur = hbm(name, tag)
            delta = sum(max(0, cur[k] - idle[k]) for k in [die, die + 1])
            if delta > 10:
                print(name, tag, "OVER LIMIT", delta)
            deltas.append(delta)
    print("delta MiB", deltas if rounds < 10 else Counter(deltas))
    if name == "dual":
        verified = [
            int(s.split()[3]) for s in lines if s.startswith("trainer verified")
        ]
        active = [int(s.split()[-1]) for s in lines if s.startswith("active free MiB")]
        assert (
            len(verified) == rounds + 1
            and len(set(verified)) == 1
            and verified[0] > max(active)
        )
        markers = [
            tuple(s.split()[3:6])
            for s in lines
            if s.startswith("trainer sentinel PASS")
        ]
        assert len(markers) == 2 * rounds + 2 and len(set(markers)) == 1
        print(
            "trainer PID, start, context",
            markers[0],
            "capacity MiB",
            verified,
            "active free MiB",
            active,
        )
    assert max(deltas) <= 10


def audit_pair(name, die, rounds):
    root = base / name
    assert (base / (name + ".log")).read_text().splitlines()[-1] == "exit 0"
    ranks = set()
    for rank in (0, 1):
        lines = (root / f"rank{rank}.log").read_text().splitlines()
        assert lines[-1] == "PAIR PASS"
        ids = set(
            re.findall(r"^sample \S+ (\(\d+, '\d+'\))", "\n".join(lines), re.MULTILINE)
        )
        assert len(ids) == 1
        ranks.update(ids)
        before = [x.split()[1:] for x in lines if x.startswith("before ")]
        after = [x.split()[1:] for x in lines if x.startswith("after ")]
        assert (
            before == after
            and len(before) == rounds
            and len({x[0] for x in before}) == 1
        )
        assert [int(x.split()[-1]) for x in lines if x.startswith("HCCL PASS")] == list(
            range(rounds + 1)
        )
        for phase in ("ckpt_release", "ckpt_restore", "ckpt_unlock"):
            if phase == "ckpt_restore":
                assert sum(x.startswith("GROUP RETRY PASS ") for x in lines) == rounds
            else:
                assert sum(x.startswith(phase + " 0 ") for x in lines) == rounds
    assert len(ranks) == 2
    idle = hbm(name, "idle2")
    delta = [
        sum(max(0, hbm(name, f"sleep{i}-{t}")[k] - idle[k]) for k in [die, die + 1])
        for i in range(rounds)
        for t in (0, 3, 10)
    ]
    print(name, "pid/start", sorted(ranks), "delta MiB", delta)
    assert max(delta) <= 10


die = min(hbm("acl", "idle2"))
for name, rounds in [("acl", 1), ("native", 2), ("mix", 2), ("dual", 2)]:
    audit(name, die, rounds, name == "mix")
audit_pair("pair", die, 2)
for rank in (0, 1):
    log = (base / "pair" / f"rank{rank}.log").read_text()
    for phase in ("backup", "restore"):
        assert (
            log.count(
                f"{phase} vote ('{phase}', 'all ranks rolled back', {-12 if rank else 0})"
            )
            == 2
        )
    assert log.count("GRAPH PASS") == 3
log = (base / "failure.log").read_text()
assert "capabilities [15, 0, 7, 0]" in log and log.endswith("ROLLBACK PASS\nexit 0\n")
print("isolated probes PASS")
if (base / "stress.status").exists():
    assert (base / "stress.status").read_text().strip() == "0"
    audit("stress100", die, 100)

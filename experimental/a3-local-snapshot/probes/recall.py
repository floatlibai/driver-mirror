"""Controlled early wake on an isolated dense test after the four RL rounds."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

if not __debug__ or os.environ.get('CARDS') != '1' or os.environ.get('WIDTH') != '1':
    raise RuntimeError('single exclusive physical card 1 with assertions required')
if os.environ.get('LD_PRELOAD') or 'local-runtime' in os.environ.get('LD_LIBRARY_PATH', ''):
    raise RuntimeError('use the original host libraries')
root = Path('results')/sys.argv[1]


def wait(path, timeout):
    end = time.monotonic() + timeout
    while not path.exists():
        if time.monotonic() >= end:
            raise TimeoutError(path)
        time.sleep(.05)


if len(sys.argv) > 2 and sys.argv[2] == 'hold':
    import torch
    import torch_npu
    torch.npu.set_device(0)
    data = torch.full((512 << 20,), 0x5a, dtype=torch.uint8, device="npu")
    torch.npu.synchronize()
    (root/'held').touch(exist_ok=False)
    wait(root/'drop', 15)
    assert (data.cpu() == 0x5a).all().item()
    print('verified', os.getpid(), data.numel())
    sys.exit(0)

sys.argv[2:] = ['1','4']
import verify_dense as test
assert (root/'recheck-v1').is_file() and (root/'returned-4').is_file()
assert not (root/'closed-5-0').exists()
test.i = 5
expected = json.loads((root/'proof-4-baseline-0-0.json').read_text())
gold = test.predict()
assert test.call('/sleep?level=1',{})['status'] == 'sleeping'
test.read('return')
assert (root/'ready-5').is_file()
with (root/'holder.log').open('x') as log, ThreadPoolExecutor(max_workers=1) as pool:
    p = subprocess.Popen([sys.executable, __file__, sys.argv[1], 'hold'], stdout=log, stderr=subprocess.STDOUT)
    try:
        wait(root/'held', 60)
        test.read('held')
        task = pool.submit(test.call, '/wake_up', {})
        wait(root/'recall-5-0', 5)
        time.sleep(1)
        observations = [json.loads(s) for s in (root/'gate.jsonl').read_text().splitlines()]
        blocked = [r for r in observations if r['label']=='recall5' and any(pid==p.pid for pid,_ in r['procs'][0])]
        assert len(blocked) >= 2 and not task.done() and not (root/'returned-5').exists()
        assert all(sum(len(v) for v in r['procs']) == 1 for r in blocked)
        test.emit(i=5, borrower=p.pid, blocked=len(blocked))
        (root/'drop').touch(exist_ok=False)
        assert p.wait(timeout=12)==0
        assert task.result(timeout=30)['status']=='awake'
    finally:
        if p.poll() is None:
            p.kill()
            p.wait()
assert (root/'returned-5').is_file()
assert test.proof('baseline') == [expected] and test.predict()==gold
test.emit(i=5,verified=True)
print('recall verified',len(blocked))

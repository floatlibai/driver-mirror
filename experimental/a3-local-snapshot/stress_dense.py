"""Continue in the same worker after verify_rl and the held-device experiment."""
import json
import os
from pathlib import Path
import sys
import time
import verify_dense as client

if not __debug__ or os.getenv('WIDTH')!='1' or os.getenv('CARDS')!='1' or client.first!=5:
    raise RuntimeError('run in the same one-card service after recall, args NAME 100 5')
root = client.out
assert (root/'returned-5').is_file()
original = json.loads((root/'proof-0-baseline-0-0.json').read_text())
assert original==json.loads((root/'proof-5-baseline-0-0.json').read_text())
proc = Path('/proc') / str(original['identity'][0])


def memory(label):
    client.read(label)
    assert (proc/'stat').read_text().split()[21] == original['identity'][1]
    rss = next(int(s.split()[1]) for s in (proc/'status').read_text().splitlines() if s.startswith('VmRSS:'))
    client.emit(i=client.i,host=label,rss_kib=rss,fds=len(list((proc/'fd').iterdir())))


client.i = client.first
gold = client.predict()
count = int(sys.argv[2])
for index in range(1, count+1):
    client.i = index + client.first
    memory('active')
    assert client.call('/sleep?level=1',{})['status']=='sleeping'
    ready = time.monotonic()
    memory('return')
    assert client.call('/is_sleeping')['is_sleeping']
    if index in (1, count//2, count):
        for delay in (3,10):
            time.sleep(max(0,ready+delay-time.monotonic()))
            memory(f'after{delay}')
    assert client.call('/wake_up',{})['status']=='awake'
    assert not client.call('/is_sleeping')['is_sleeping']
    assert client.proof('baseline')==[original]
    assert client.predict()==gold
    memory('wake')
    client.emit(i=client.i,verified=True)
    print('verified',index,flush=True)

"""Weight updates only affect an isolated writable copy of the dense checkpoint."""
import os
import json
import time
import shutil
from pathlib import Path
import verify_dense as test

call,proof,read = test.call,test.proof,test.read
file = Path('Qwen-RL/model.safetensors')
source = Path('Qwen3-0.6B/model.safetensors')
assert not file.samefile(source) and file.resolve().parent == Path.cwd()/'Qwen-RL'


def install(name, updated):
    tmp = file.with_suffix('.next')
    with source.open('rb') as f, tmp.open('xb') as out:
        shutil.copyfileobj(f,out)
    if updated:
        with tmp.open('r+b') as f:
            n = int.from_bytes(f.read(8),'little')
            assert n < 16<<20
            metadata = json.loads(f.read(n))[name]
            assert metadata['dtype']=='BF16'
            offset = 8+n+metadata['data_offsets'][0]
            f.seek(offset)
            value=f.read(1)[0]
            f.seek(offset)
            f.write(bytes([value^1]))
    os.replace(tmp,file)


test.i=0
gold=test.predict()
original=proof('baseline')
name=original[0]['marker']
mark=proof('mark')
assert mark[0]['sha256']!=original[0]['sha256']
assert proof('check')==mark
for i,level in enumerate([1,2,1,2],1):
    test.i=i
    expected=mark if i in (2,3) else original
    read('active')
    call(f'/sleep?level={level}',{})
    ready=time.monotonic()
    read('return')
    assert call('/is_sleeping')['is_sleeping']
    if level==2:
        install(name,i==2)
    for delay in [3,10]:
        time.sleep(max(0,ready+delay-time.monotonic()))
        read(f'after{delay}')
    status=call('/wake_up?tags=weights',{})
    assert status['status']=='sleeping'
    assert call('/is_sleeping')['is_sleeping']
    time.sleep(.6)
    read('weights')
    if level==2:
        call('/collective_rpc',{'method':'reload_weights','kwargs':{}})
    assert proof('reloaded')==expected
    assert call('/wake_up?tags=kv_cache',{})['status']=='awake'
    assert not call('/is_sleeping')['is_sleeping']
    time.sleep(.6)
    read('wake')
    assert proof('baseline')==expected
    result=test.predict()
    if i==2:
        updated_gold=result
    else:
        assert result==(updated_gold if i==3 else gold)
    test.emit(i=i,level=level,verified=True)
    print('verified',i,level,flush=True)

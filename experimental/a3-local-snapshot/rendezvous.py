"""Local CPU exchange for new HCOMM root information. Files contain no model data."""
from pathlib import Path
import hashlib,os,time,ctypes as c
def exchange_callback(directory,generation):
    @c.CFUNCTYPE(c.c_int,c.c_char_p,c.c_uint32,c.c_uint32,c.c_void_p,c.c_uint32,c.c_void_p)
    def exchange(key,rank,size,buf,n,_):
        try:
            token=hashlib.sha256(key).hexdigest()
            dst=Path(directory)/f'root-{generation}-{token}'
            print('HCOMM root',rank,size,token[:12],generation,flush=True)
            if not 1<=n<=16384 or rank>=size:
                return 1
            if rank==0:
                tmp=dst.with_suffix('.part')
                with os.fdopen(os.open(tmp,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600),'wb') as f:
                    f.write(c.string_at(buf,n))
                tmp.rename(dst)
            else:
                deadline=time.monotonic()+60
                while not dst.exists():
                    if time.monotonic()>deadline:return 1
                    time.sleep(.01)
                data=dst.read_bytes()
                if len(data)!=n:return 1
                c.memmove(buf,data,n)
            return 0
        except BaseException as exc:
            print('HCOMM exchange error',repr(exc),flush=True)
            return 1
    return exchange

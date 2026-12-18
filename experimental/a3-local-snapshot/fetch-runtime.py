"""Populate the upstream runtime offline cache from its pinned download list."""
import concurrent.futures,re,sys,hashlib,subprocess
from pathlib import Path
src=Path(sys.argv[1])/'download_3rd_party.sh'
s=src.read_text()
if 'HCOMM_UTILS_SHA256' in s:
    digest=re.search(r'HCOMM_UTILS_SHA256="([0-9a-f]{64})"',s)[1]
    s=s.replace('${HCOMM_UTILS_SHA256}',digest).replace('${HCOMM_UTILS_FILE}','cann-hcomm-utils_9.2.0_linux-x86_64.tar.gz')
obs=re.search(r'OBS_URL="([^"]+)"',s)[1]
files=re.findall(r'^\s*"([^" ]+) ([a-f0-9]{64}) ([^"]+)"',s.replace('${OBS_URL}',obs),re.M)
def fetch(job):
    url,digest,name=job
    if 'aarch64' in name or name.startswith('mockcpp') or name.startswith('patch/mockcpp'):return
    assert url.startswith('https://') and '..' not in name and not name.startswith('/')
    out=Path('runtime-cache')/name
    out.parent.mkdir(exist_ok=True,parents=True)
    if out.exists() and hashlib.sha256(out.read_bytes()).hexdigest()==digest:return
    temp=out.with_suffix('.part')
    rc=subprocess.run(['curl','--fail','--location','--connect-timeout','8','--retry','1','--max-time','180','-sS',url,'-o',str(temp)]).returncode
    if not rc and hashlib.sha256(temp.read_bytes()).hexdigest()==digest:
        temp.rename(out)
        print('verified',name,flush=True)
    else:
        print('failed',name,flush=True)
        return name
assert files
with concurrent.futures.ThreadPoolExecutor(4) as pool:
    if list(filter(bool,pool.map(fetch,files))): sys.exit(1)

from pathlib import Path
from urllib.request import urlopen
from concurrent.futures import ThreadPoolExecutor
import shutil,hashlib,subprocess
base=Path(__file__).resolve().parents[1]/'clmu_runs/inputdata'
paths={Path(line.split('=',1)[1].strip()) for f in Path('Buildconf').glob('*.input_data_list') for line in f.read_text().splitlines() if '=' in line}
def fetch(p):
 if not p.is_relative_to(base) or p.exists():return
 url='https://svn-ccsm-inputdata.cgd.ucar.edu/trunk/inputdata/'+str(p.relative_to(base))
 p.parent.mkdir(exist_ok=True,parents=True)
 tmp=p.with_suffix('.part')
 try:
  with urlopen(url,timeout=90) as r,tmp.open('wb') as w:shutil.copyfileobj(r,w)
  subprocess.run(['ncdump','-k',str(tmp)],check=True)
  with tmp.open('rb') as f:print(p.name,tmp.stat().st_size,hashlib.file_digest(f,'sha256').hexdigest(),flush=True)
  tmp.replace(p)
 except Exception as e:print(p.name,str(e),flush=True)
with ThreadPoolExecutor(3) as pool:list(pool.map(fetch,paths))

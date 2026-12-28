"""Paced HTTP snapshots. Public HTTP(S) resources only."""
from collections import defaultdict,deque
from dataclasses import dataclass
from heapq import heappop,heappush
from concurrent.futures import ThreadPoolExecutor,wait,FIRST_COMPLETED
from urllib.parse import urlsplit,urljoin
import os,time,socket,ipaddress,requests,json,re,hashlib,tempfile,zipfile,sys,datetime
from pathlib import Path
from urllib.robotparser import RobotFileParser
from functools import lru_cache
from threading import Lock
AGENT="SequenceFold/1.0 (public document indexing)"
@lru_cache(maxsize=10000)
def public_host(host):
 try:
  answers=socket.getaddrinfo(host,None,type=socket.SOCK_STREAM)
  return bool(answers) and all(ipaddress.ip_address(x[-1][0]).is_global for x in answers)
 except (OSError,ValueError):return False
def allowed(url):
 try:
  p=urlsplit(url)
  return p.scheme in ('https','http') and not p.username and not p.password and p.port in (None,80,443) and bool(p.hostname) and '\\' not in url and public_host(p.hostname)
 except ValueError:return False
def transport(key):
 o=urlsplit(key);return o.scheme+'://'+o.netloc
def origin(key):return (urlsplit(key).hostname or '').removeprefix('www.')
DEFAULT_BYTES=3000000
MAX_BYTES=12000000
def response_limit(value):
 return min(MAX_BYTES,value) if type(value) is int and value>0 else DEFAULT_BYTES
def retrieve(url,cap=DEFAULT_BYTES,delay=9,digest_only=False):
 accept='application/pdf' if digest_only else 'text/html,application/xml,application/json,application/rss+xml,*/*;q=0.2'
 for _ in range(5):
  if not allowed(url):return url,0,b''
  with requests.get(url,headers={'User-Agent':AGENT,'Accept':accept},timeout=(4,delay),allow_redirects=False,stream=True) as r:
   if r.is_redirect:
    url=urljoin(url,r.headers['location']);continue
   if r.status_code!=200:return url,r.status_code,b''
   mime=r.headers.get('content-type','').split(';',1)[0].strip().lower()
   if digest_only:
    if mime!='application/pdf':return url,415,b''
    sha=hashlib.sha256();prefix=b'';total=0
    for blk in r.iter_content(32768):
     total+=len(blk)
     if total>cap:return url,413,b''
     prefix+=blk[:5-len(prefix)]
     if not b'%PDF-'.startswith(prefix):return url,415,b''
     sha.update(blk)
    if prefix!=b'%PDF-' or total<=5:return url,415,b''
    return url,200,sha.hexdigest().encode('ascii')
   if re.match(r'image/|video/|audio/|application/(zip|octet-stream|pdf)',mime):return url,415,b''
   buf=bytearray()
   for blk in r.iter_content(32768):
    buf.extend(blk)
    if len(buf)>cap:return url,413,b''
   return url,200,bytes(buf)
 return url,310,b''
@dataclass(frozen=True)
class Deferred:
 ready:float

class Client:
 def __init__(self,pace=1.25):
  self.policy={}; self.next={}; self.locks=defaultdict(Lock);self.pace=pace
 def step(self,url):
  return self.fetch(url,defer=True)
 def step_task(self,item):
  return self.fetch(item['url'],defer=True,cap=response_limit(item.get('max_bytes')),digest_only=item.get('digest_only') is True)
 def fetch(self,url,defer=False,cap=DEFAULT_BYTES,digest_only=False):
  base=transport(url);host=origin(url)
  try:
   with self.locks[host]:
    if base not in self.policy:
     _,status,raw=retrieve(base+'/robots.txt',540000,6)
     if status==200:
      rules=RobotFileParser();rules.parse(raw.decode(errors='ignore').splitlines());self.policy[base]=rules
     elif status in (404,410):self.policy[base]=True
     else:self.policy[base]=False
     policy=self.policy[base]
     delay=(policy.crawl_delay('SequenceFold') or 0) if isinstance(policy,RobotFileParser) else 0
     self.next[host]=time.monotonic()+max(self.pace,delay)
    policy=self.policy[base]
    if not policy or (policy is not True and not policy.can_fetch('SequenceFold',url)):return url,403,b''
    gap=max(self.pace,(policy.crawl_delay('SequenceFold') or 0) if policy is not True else 0)
    if gap>300:return url,429,b''
    ready=self.next.get(host,0)
    delay=ready-time.monotonic()
    if defer and delay>0:return Deferred(ready)
    if delay>0:time.sleep(delay)
    try:
     dest,status,b=retrieve(url,response_limit(cap),digest_only=digest_only)
     if status==429:self.policy[base]=False
     return dest,status,b
    finally:self.next[host]=time.monotonic()+gap
  except Exception:return url,0,b''
class Storage:
 def __init__(self,url,token):
  self.url=url.rstrip('/')+'/'
  self.token=token
  if not self.url.startswith('https://'):raise ValueError('HTTPS required')
 def request(self,key,content=None,optional=False):
  if not re.fullmatch('[a-zA-Z0-9_./-]+',key) or '..' in key:raise ValueError('Bad object key')
  for i in range(5):
   try:
    r=requests.request('GET' if content is None else 'PUT',self.url+key,headers={'Authorization':'Bearer '+self.token,'Content-Type':'application/octet-stream'},data=content,allow_redirects=False,timeout=(10,90))
    if r.status_code==404 and optional:return None
    if r.status_code in (200,201,204):return r.content
   except requests.RequestException:pass
   time.sleep(1.5**i)
  raise RuntimeError("Object transport failed")
 def publish(self,k,v):
  h=hashlib.sha256(v).hexdigest()
  self.request(k,v)
  if hashlib.sha256(self.request(k)).hexdigest()!=h:raise ValueError('readback mismatch')
  return h

def collect(plan,fold,client,budget=3000,seconds=780,workers=32):
 """Bounded breadth-first crawl. Parser receives (task,url,status,body); returns follow-up tasks."""
 todo=defaultdict(deque);waiting=deque();active=set();seen=set()
 def add(tasks):
  for item in tasks:
   url=item['url']
   try:domain=origin(url)
   except (ValueError,TypeError):continue
   if not domain or url in seen or len(seen)>=budget*4:continue
   seen.add(url)
   if not todo[domain] and domain not in active:waiting.append(domain)
   todo[domain].append(item)
 add(plan)
 count=success=0;deadline=time.monotonic()+seconds
 delayed=[];step=getattr(client,'step',client.fetch)
 sized=getattr(client,'step_task',None)
 with ThreadPoolExecutor(max_workers=workers) as pool:
  pending={}
  while pending or waiting or delayed:
   now=time.monotonic()
   while delayed and delayed[0][0]<=now:
    _,domain=heappop(delayed)
    waiting.append(domain)
   while len(pending)<workers and waiting and count+len(pending)<budget and time.monotonic()<deadline:
    domain=waiting.popleft();item=todo[domain].popleft();active.add(domain)
    run=sized if sized and ('max_bytes' in item or item.get('digest_only') is True) else step
    pending[pool.submit(run,item if run is sized else item['url'])]=(domain,item)
   if not pending:
    if not delayed or count>=budget or delayed[0][0]>=deadline:break
    # Preserve a remote wait in the frontier once useful concurrent work has drained.
    delay=max(0,delayed[0][0]-time.monotonic())
    if success and delay>15:break
    time.sleep(delay)
    continue
   timeout=None
   if delayed and len(pending)<workers and count+len(pending)<budget and delayed[0][0]<deadline:
    timeout=max(0,delayed[0][0]-time.monotonic())
   for future in wait(pending,timeout=timeout,return_when=FIRST_COMPLETED).done:
    domain,item=pending.pop(future)
    result=future.result()
    if isinstance(result,Deferred):
     todo[domain].appendleft(item)
     heappush(delayed,(result.ready,domain))
     active.remove(domain)
     continue
    url,status,body=result
    count+=1;success+=status==200
    add(fold(item,url,status,body) or [])
    active.remove(domain)
    if todo[domain]:waiting.append(domain)
 return {'requested':count,'ok':success,'pending':[x for queue in todo.values() for x in queue]}

def build(adapter,store):
 plan=adapter.begin(store)
 stats=collect(plan,adapter.consume,Client(),budget=min(5000,adapter.limit),seconds=min(1100,adapter.deadline),workers=40)
 if not stats['ok']:raise RuntimeError('empty input')
 revision,files=adapter.finish(stats)
 if not re.fullmatch('[0-9T-]+',revision):raise ValueError('bad revision')
 digests={}
 for key,buf in files.items():
  digests[key]=store.publish('versions/'+revision+'/'+key,buf)
 receipt=json.dumps({'revision':revision,'digests':digests},sort_keys=True,separators=(',',':')).encode()
 store.publish('current',receipt)
 return hashlib.sha256(receipt).hexdigest()
def install(bundle,digest,dest):
 if not re.fullmatch('[a-f0-9]{64}',digest) or hashlib.sha256(bundle).hexdigest()!=digest:raise ValueError('adapter verification failed')
 import io
 with zipfile.ZipFile(io.BytesIO(bundle)) as archive:
  for item in archive.infolist():
   if '..' in item.filename or item.filename.startswith('/') or '\\' in item.filename:raise ValueError('unexpected path')
  archive.extractall(dest)
def release():
 store=Storage(os.environ['STORE_URL'],os.environ['STORE_TOKEN'])
 digest=os.environ['ADAPTER_SHA256']
 with tempfile.TemporaryDirectory() as home:
  install(store.request('packages/'+digest+'.zip'),digest,home)
  sys.path.insert(0,home)
  import adapter
  receipt=build(adapter,store)
  Path('receipt.txt').write_text(datetime.datetime.now(datetime.timezone.utc).date().isoformat()+' '+receipt+'\n')
if __name__=='__main__':
 try:release()
 except Exception as exc:
  print('Snapshot build failed:',type(exc).__name__)
  sys.exit(1)
 print('Snapshot published. Integrity checks passed.')


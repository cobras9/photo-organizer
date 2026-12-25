"""Photo Organizer v2.0. Same-volume cut/move with durable per-file audit."""
import os,sqlite3,threading,time,uuid,json,hashlib,logging
from datetime import datetime,timezone
from pathlib import Path
from fastapi import FastAPI,HTTPException,Request
from fastapi.responses import FileResponse,JSONResponse
from pydantic import BaseModel
from PIL import Image,ImageOps,ImageFilter
ROOT=Path(__file__).resolve().parents[1];DATA=ROOT/'data';DATA.mkdir(exist_ok=True);DB=DATA/'media.db';DIST=ROOT/'frontend/dist'
PHOTOS={'.jpg','.jpeg','.png'};VIDEOS={'.mp4'}
app=FastAPI(title='Photo Organizer v2.0');mutex=threading.RLock();stop=threading.Event();state={'running':False,'phase':'idle','processed':0,'moved':0,'skipped':0,'errors':0,'current':''}
logging.basicConfig(level=logging.INFO)
def db():
 c=sqlite3.connect(DB,timeout=30);c.row_factory=sqlite3.Row;c.execute('PRAGMA busy_timeout=30000');return c
with db() as c:
 c.executescript('''CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,created TEXT,status TEXT,source_roots TEXT,destination TEXT,summary TEXT);
 CREATE TABLE IF NOT EXISTS move_log(id INTEGER PRIMARY KEY AUTOINCREMENT,job_id TEXT,source TEXT,target TEXT,kind TEXT,status TEXT,reason TEXT,created TEXT);
 CREATE INDEX IF NOT EXISTS ix_job_log ON move_log(job_id,status);
 CREATE TABLE IF NOT EXISTS media(path TEXT PRIMARY KEY,kind TEXT,size INTEGER,mtime REAL,year INTEGER,month INTEGER,captured TEXT,extension TEXT,phash TEXT,width INTEGER,height INTEGER,sha256 TEXT,blur REAL);''')
 old={r['name'] for r in c.execute('PRAGMA table_info(media)')}
 for col,typ in [('kind','TEXT'),('size','INTEGER'),('mtime','REAL'),('year','INTEGER'),('month','INTEGER'),('captured','TEXT'),('extension','TEXT'),('phash','TEXT'),('width','INTEGER'),('height','INTEGER'),('sha256','TEXT'),('blur','REAL')]:
  if col not in old:c.execute(f'ALTER TABLE media ADD COLUMN {col} {typ}')
@app.middleware('http')
async def error_json(request:Request,call_next):
 rid=uuid.uuid4().hex[:12]
 try:
  r=await call_next(request);r.headers['X-Request-ID']=rid;return r
 except Exception:
  logging.exception('Request %s %s %s failed',rid,request.method,request.url.path)
  return JSONResponse(status_code=500,content={'error':{'message':'Internal server error; see Windows console','request_id':rid,'path':request.url.path}},headers={'X-Request-ID':rid})
class RunReq(BaseModel):sources:list[str];destination:str;confirm_backup:bool=False;include_nonmedia:bool=True
class AnalyzeReq(BaseModel):mode:str

def classify(p):
 e=p.suffix.lower()
 return 'photo' if e in PHOTOS else 'video' if e in VIDEOS else 'non-media'
def capture(p):
 if classify(p)!='photo':return None
 try:
  with Image.open(p) as im:
   ex=im.getexif()
   for tag in (36867,36868,306):
    val=ex.get(tag)
    if val:
     try:return datetime.strptime(str(val)[:19],'%Y:%m:%d %H:%M:%S').isoformat()
     except ValueError:pass
 except Exception:pass
 return None

def same_volume(src,dest):
 if os.name=='nt':return src.drive.lower()==dest.drive.lower()
 p=dest.parent
 while not p.exists() and p!=p.parent:p=p.parent
 return os.stat(src).st_dev==os.stat(p).st_dev

def log_entry(c,jid,src,target,kind,status,reason=''):
 c.execute('INSERT INTO move_log(job_id,source,target,kind,status,reason,created) VALUES(?,?,?,?,?,?,?)',(jid,str(src),str(target),kind,status,reason,datetime.now(timezone.utc).isoformat()))
 c.commit()
 with mutex:
  state['processed']+=1;state['current']=str(src)
  if status=='moved':state['moved']+=1
  elif status=='skipped':state['skipped']+=1
  else:state['errors']+=1

def move_worker(jid,roots,dest,include_nonmedia):
 try:
  with db() as c:
   with mutex:state['phase']='scan + classify + cut'
   for root in roots:
    for folder,dirs,files in os.walk(root):
     if stop.is_set():break
     here=Path(folder).resolve()
     dirs[:]=[d for d in dirs if not (here/d).resolve().is_relative_to(dest)]
     for name in files:
      if stop.is_set():break
      src=Path(folder)/name
      if src.resolve().is_relative_to(dest):continue
      kind=classify(src)
      if kind=='non-media' and not include_nonmedia:
       log_entry(c,jid,src,'',kind,'skipped','Non-media disabled');continue
      try:
       st=src.stat()
       date=capture(src) if kind=='photo' else None
       year=str(datetime.fromisoformat(date).year) if date else 'Unknown_Date'
       if kind=='photo':target=dest/'Photos'/year/src.name
       elif kind=='video':target=dest/'Videos'/'Unknown_Date'/src.name
       else:target=dest/'non-media'/src.name
       if not same_volume(src,target):log_entry(c,jid,src,target,kind,'skipped','Different volume: cut-only mode');continue
       target.parent.mkdir(parents=True,exist_ok=True)
       # Never silently overwrite. Resolve collision by placing file under Conflicts with stable unique name.
       if target.exists():
        suffix=hashlib.sha256(str(src).encode()).hexdigest()[:12]
        target=dest/'Review_Conflicts'/kind/(suffix+'_'+src.name)
        if target.exists():log_entry(c,jid,src,target,kind,'skipped','Collision target already exists');continue
       os.rename(src,target) # same-volume cut, no full-size copy
       c.execute('DELETE FROM media WHERE path IN (?,?)',(str(src),str(target)))
       c.execute('INSERT INTO media(path,kind,size,mtime,year,month,captured,extension) VALUES(?,?,?,?,?,?,?,?)',(str(target),kind,st.st_size,st.st_mtime,int(year) if year!='Unknown_Date' else None,datetime.fromisoformat(date).month if date else None,date,src.suffix.lower()))
       c.commit()
       log_entry(c,jid,src,target,kind,'moved')
      except Exception as e:
       logging.exception('Move failed: %s',src)
       log_entry(c,jid,src,'',kind,'error',f'{type(e).__name__}: {e}'[:500])
    if stop.is_set():break
   status='stopped' if stop.is_set() else 'completed'
   c.execute('UPDATE jobs SET status=?,summary=? WHERE id=?',(status,json.dumps({k:state[k] for k in ('processed','moved','skipped','errors')}),jid));c.commit()
 except Exception:
  logging.exception('Pipeline failed')
  with db() as c:c.execute('UPDATE jobs SET status=? WHERE id=?',('failed',jid))
 finally:
  with mutex:state.update(running=False,phase='idle',current='')
@app.post('/api/run')
def run(req:RunReq):
 if not req.confirm_backup:raise HTTPException(400,'Confirm independent backup before moving originals')
 if not 1<=len(req.sources)<=20:raise HTTPException(400,'Choose 1-20 source folders')
 roots=[Path(x).resolve() for x in req.sources];dest=Path(req.destination).resolve()
 if any(not r.is_dir() for r in roots):raise HTTPException(400,'Source folder missing')
 if dest==Path(dest.anchor):raise HTTPException(400,'Destination cannot be drive root')
 if any(dest==r for r in roots):raise HTTPException(400,'Destination cannot equal source root')
 with mutex:
  if state['running']:raise HTTPException(409,'Another job is running')
  state.update(running=True,phase='starting',processed=0,moved=0,skipped=0,errors=0,current='');stop.clear()
 jid=uuid.uuid4().hex
 with db() as c:c.execute('INSERT INTO jobs VALUES(?,?,?,?,?,?)',(jid,datetime.now(timezone.utc).isoformat(),'running',json.dumps([str(x) for x in roots]),str(dest),'{}'))
 threading.Thread(target=move_worker,args=(jid,roots,dest,req.include_nonmedia),daemon=True).start()
 return {'job_id':jid,'message':'Scan + classify + CUT started'}
@app.post('/api/stop')
def stop_job():stop.set();return {'ok':True}
@app.get('/api/status')
def status():return dict(state)
@app.get('/api/jobs')
def jobs():
 with db() as c:return {'items':[dict(r) for r in c.execute('SELECT id,created,status,destination,summary FROM jobs ORDER BY created DESC LIMIT 30')]}
@app.get('/api/jobs/{job_id}/files')
def job_files(job_id:str,status:str='',limit:int=300):
 if status not in ('','moved','skipped','error'):raise HTTPException(400)
 with db() as c:
  where=' WHERE job_id=?'+(' AND status=?' if status else '')
  args=[job_id]+([status] if status else [])
  total=c.execute('SELECT COUNT(*) FROM move_log'+where,args).fetchone()[0]
  return {'total':total,'items':[dict(r) for r in c.execute('SELECT source,target,kind,status,reason FROM move_log'+where+' ORDER BY id DESC LIMIT ?',args+[min(max(limit,1),1000)])]}
@app.get('/api/stats')
def stats():
 with db() as c:return {'files':c.execute('SELECT COUNT(*) FROM media').fetchone()[0]}
@app.get('/api/diagnostics/health')
def health():return {'ok':True,'version':'2.0'}
@app.get('/')
def home():
 p=DIST/'index.html'
 if not p.exists():raise HTTPException(503,'Build frontend first')
 return FileResponse(p,media_type='text/html')
@app.get('/assets/{name}')
def asset(name:str):
 p=DIST/'assets'/name
 if not p.is_file():raise HTTPException(404)
 return FileResponse(p,media_type={'.js':'text/javascript','.css':'text/css'}.get(p.suffix,'application/octet-stream'))

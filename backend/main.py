import hashlib,json,logging,os,sqlite3,threading,uuid
from datetime import datetime,timezone
from pathlib import Path
from fastapi import FastAPI,HTTPException
from fastapi.responses import FileResponse,JSONResponse
from pydantic import BaseModel
from PIL import Image
ROOT=Path(__file__).resolve().parents[1];DATA=ROOT/'data';DATA.mkdir(exist_ok=True);DB=DATA/'media.db';DIST=ROOT/'frontend/dist'
PHOTOS={'.jpg','.jpeg','.png'};VIDEOS={'.mp4'}
app=FastAPI(title='Photo Organizer v2.3');lock=threading.Lock();stop=threading.Event();state={'running':False,'phase':'idle','processed':0,'moved':0,'duplicates':0,'skipped':0,'errors':0,'current':''}
def db():
 c=sqlite3.connect(DB,timeout=30);c.row_factory=sqlite3.Row;c.execute('PRAGMA busy_timeout=30000');return c
with db() as c:
 c.executescript('''CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,created TEXT,status TEXT,source_roots TEXT,destination TEXT,summary TEXT);
 CREATE TABLE IF NOT EXISTS move_log(id INTEGER PRIMARY KEY AUTOINCREMENT,job_id TEXT,source TEXT,target TEXT,kind TEXT,status TEXT,reason TEXT,created TEXT);
 CREATE INDEX IF NOT EXISTS ix_job_log ON move_log(job_id,status);
 CREATE TABLE IF NOT EXISTS media(path TEXT PRIMARY KEY,kind TEXT,size INTEGER,mtime REAL,year INTEGER,month INTEGER,captured TEXT,extension TEXT,phash TEXT,width INTEGER,height INTEGER,sha256 TEXT,blur REAL);
 CREATE TABLE IF NOT EXISTS tool_moves(id INTEGER PRIMARY KEY AUTOINCREMENT,source TEXT NOT NULL,target TEXT NOT NULL,operation TEXT NOT NULL,created TEXT NOT NULL,undone INTEGER NOT NULL DEFAULT 0);''')
 cols={x['name'] for x in c.execute('PRAGMA table_info(media)')}
 for name,typ in [('kind','TEXT'),('size','INTEGER'),('mtime','REAL'),('year','INTEGER'),('month','INTEGER'),('captured','TEXT'),('extension','TEXT'),('phash','TEXT'),('width','INTEGER'),('height','INTEGER'),('sha256','TEXT'),('blur','REAL')]:
  if name not in cols:c.execute(f'ALTER TABLE media ADD COLUMN {name} {typ}')
def kind(p):return 'photo' if p.suffix.lower() in PHOTOS else 'video' if p.suffix.lower() in VIDEOS else 'non-media'
def capture(p):
 if kind(p)!='photo':return None
 try:
  with Image.open(p) as im:
   ex=im.getexif()
   for tag in (36867,36868,306):
    v=ex.get(tag)
    if v:
     try:return datetime.strptime(str(v)[:19],'%Y:%m:%d %H:%M:%S').isoformat()
     except ValueError:pass
 except Exception:pass
 return None
def digest(p):
 h=hashlib.sha256()
 with p.open('rb') as f:
  for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
 return h.hexdigest()
def same_volume(src,dst):
 if os.name=='nt':return src.drive.casefold()==dst.drive.casefold()
 parent=dst.parent
 while not parent.exists() and parent!=parent.parent:parent=parent.parent
 return os.stat(src).st_dev==os.stat(parent).st_dev
def log(c,jid,src,target,k,status,reason=''):
 c.execute('INSERT INTO move_log(job_id,source,target,kind,status,reason,created) VALUES(?,?,?,?,?,?,?)',(jid,str(src),str(target),k,status,reason,datetime.now(timezone.utc).isoformat()));c.commit()
 with lock:
  state['processed']+=1;state['current']=str(src)
  state[{'moved':'moved','duplicate':'duplicates','skipped':'skipped','error':'errors'}[status]]+=1
def unique(base,src):
 if not base.exists():return base
 prefix=hashlib.sha256(str(src).encode('utf-8')).hexdigest()[:12];candidate=base.with_name(prefix+'_'+base.name);n=1
 while candidate.exists():candidate=base.with_name(prefix+f'_{n}_'+base.name);n+=1
 return candidate

def original_name_target(base,filename):
 """Preserve filename by isolating collisions in numbered subdirectories."""
 base.mkdir(parents=True,exist_ok=True)
 if not base.is_dir():raise OSError(f'Destination directory unavailable: {base}')
 target=base/filename
 if not target.exists():return target
 n=1
 while True:
  folder=base/f'Conflict_{n:03d}'
  candidate=folder/filename
  if not candidate.exists():
   folder.mkdir(parents=True,exist_ok=True)
   return candidate
  n+=1

def worker(jid,roots,dest,nonmedia):
 try:
  with db() as c:
   with lock:state['phase']='scan + SHA-256 + cut'
   for root in roots:
    for folder,dirs,files in os.walk(root):
     if stop.is_set():break
     here=Path(folder).resolve()
     dirs[:]=[d for d in dirs if not (here/d).resolve().is_relative_to(dest) and not (here/d).is_symlink()]
     for filename in files:
      if stop.is_set():break
      src=here/filename;k=kind(src)
      if src.is_symlink():log(c,jid,src,'',k,'skipped','Symbolic link');continue
      if src.resolve().is_relative_to(dest):continue
      if k=='non-media' and not nonmedia:log(c,jid,src,'',k,'skipped','Non-media disabled');continue
      try:
       date=capture(src);year=str(datetime.fromisoformat(date).year) if date else 'Unknown_Date'
       base=dest/('Photos' if k=='photo' else 'Videos' if k=='video' else 'non-media')
       if k!='non-media':base=base/(year if k=='photo' else 'Unknown_Date')
       target=base/src.name
       if not same_volume(src,target):log(c,jid,src,target,k,'skipped','Different volume: cut-only mode');continue
       base.mkdir(parents=True,exist_ok=True)
       if not base.is_dir():raise OSError(f'Destination directory unavailable: {base}')
       original=src.stat();source_hash=digest(src);match=None
       for row in c.execute('SELECT path FROM media WHERE size=? AND sha256=?',(original.st_size,source_hash)):
        existing=Path(row['path'])
        if existing.exists() and existing!=src and existing.stat().st_size==original.st_size and digest(existing)==source_hash:match=existing;break
       if match is None and target.exists() and target!=src and target.stat().st_size==original.st_size and digest(target)==source_hash:match=target
       status='moved';reason=''
       if match is not None:
        category='Photos' if k=='photo' else 'Videos' if k=='video' else 'non-media'
        review_year=year if k=='photo' else 'Unknown_Date'
        base=dest/'Review_Duplicates'/category/review_year
        target=original_name_target(base,src.name)
        status='duplicate';reason=f'Exact SHA-256 duplicate of {match}'
       elif target.exists():
        base=dest/'Review_Conflicts'/k;base.mkdir(parents=True,exist_ok=True)
        if not base.is_dir():raise OSError(f'Conflict directory unavailable: {base}')
        target=unique(base/src.name,src);reason='Filename conflict; contents differ'
       if target.exists():raise FileExistsError(str(target))
       os.rename(src,target)
       if src.exists() or not target.is_file() or target.stat().st_size!=original.st_size or digest(target)!=source_hash:raise OSError('Post-move verification failed; inspect source and destination')
       c.execute('DELETE FROM media WHERE path=?',(str(src),))
       c.execute('INSERT OR REPLACE INTO media(path,kind,size,mtime,year,month,captured,extension,sha256) VALUES(?,?,?,?,?,?,?,?,?)',(str(target),k,original.st_size,original.st_mtime,int(year) if k=='photo' and date else None,datetime.fromisoformat(date).month if date else None,date,src.suffix.lower(),source_hash));c.commit()
       log(c,jid,src,target,k,status,reason)
       c.execute('INSERT INTO tool_moves(source,target,operation,created) VALUES(?,?,?,?)',(str(src),str(target),'organize_'+status,datetime.now(timezone.utc).isoformat()));c.commit()
      except Exception as e:
       logging.exception('Move failed: %s',src)
       log(c,jid,src,'',k,'error',f'{type(e).__name__}: {e}'[:800])
    if stop.is_set():break
   result='stopped' if stop.is_set() else 'completed'
   with lock:summary={k:state[k] for k in ('processed','moved','duplicates','skipped','errors')}
   c.execute('UPDATE jobs SET status=?,summary=? WHERE id=?',(result,json.dumps(summary),jid));c.commit()
 except Exception:
  logging.exception('Job failed')
  with db() as c:c.execute('UPDATE jobs SET status=? WHERE id=?',('failed',jid))
 finally:
  with lock:state['running']=False;state['phase']='idle';state['current']=''
class Run(BaseModel):
 sources:list[str];destination:str;include_nonmedia:bool=True;backup_confirmed:bool=False
@app.post('/api/run')
def run(req:Run):
 if not req.backup_confirmed:raise HTTPException(400,'Confirm independent backup before moving originals')
 if not 1<=len(req.sources)<=20:raise HTTPException(400,'Choose 1-20 source folders')
 roots=[Path(x).resolve() for x in req.sources];dest=Path(req.destination).resolve()
 if any(not r.is_dir() for r in roots):raise HTTPException(400,'Source folder missing')
 if not req.destination.strip() or dest==Path(dest.anchor):raise HTTPException(400,'Destination cannot be drive root')
 if any(dest==r or r.is_relative_to(dest) for r in roots):raise HTTPException(400,'Source cannot be inside destination')
 with lock:
  if state['running']:raise HTTPException(409,'Another job is running')
  state.update(running=True,phase='starting',processed=0,moved=0,duplicates=0,skipped=0,errors=0,current='');stop.clear()
 jid=uuid.uuid4().hex
 try:
  with db() as c:c.execute('INSERT INTO jobs VALUES(?,?,?,?,?,?)',(jid,datetime.now(timezone.utc).isoformat(),'running',json.dumps([str(x) for x in roots]),str(dest),'{}'))
  threading.Thread(target=worker,args=(jid,roots,dest,req.include_nonmedia),daemon=True).start()
 except Exception:
  with lock:state['running']=False
  raise
 return {'job_id':jid,'message':'Scan + analyze + CUT started'}
@app.post('/api/stop')
def stop_job():stop.set();return {'ok':True}
@app.get('/api/status')
def status():return dict(state)
@app.get('/api/jobs')
def jobs():
 with db() as c:return {'items':[dict(r) for r in c.execute('SELECT id,created,status,destination,summary FROM jobs ORDER BY created DESC LIMIT 30')]}
@app.get('/api/jobs/{job_id}/files')
def files(job_id:str,status:str='',limit:int=300):
 if status not in ('','moved','duplicate','skipped','error'):raise HTTPException(400,'Invalid status')
 with db() as c:
  clause=' WHERE job_id=?'+(' AND status=?' if status else '');args=[job_id]+([status] if status else [])
  total=c.execute('SELECT COUNT(*) FROM move_log'+clause,args).fetchone()[0]
  return {'total':total,'items':[dict(r) for r in c.execute('SELECT source,target,kind,status,reason FROM move_log'+clause+' ORDER BY id DESC LIMIT ?',args+[min(max(limit,1),1000)])]}
@app.get('/api/stats')
def stats():
 with db() as c:return {'files':c.execute('SELECT COUNT(*) FROM media').fetchone()[0]}
@app.get('/api/diagnostics/health')
def health():return {'ok':True,'version':'2.3'}
@app.exception_handler(Exception)
async def error_handler(request,exc):
 logging.exception('Unhandled API error',exc_info=exc)
 return JSONResponse(status_code=500,content={'error':'Internal server error','detail':str(exc),'path':str(request.url.path)})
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
from .optional_tools import router as tools_router
app.include_router(tools_router)

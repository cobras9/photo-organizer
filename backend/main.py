"""Photo Organizer v1.6: same-volume move-only media organization."""
import hashlib,json,os,sqlite3,threading,time,uuid
from datetime import datetime
from pathlib import Path
from fastapi import FastAPI,HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel
from PIL import Image

ROOT=Path(__file__).resolve().parents[1]
DB=ROOT/'data'/'media.db';DIST=ROOT/'frontend'/'dist';DB.parent.mkdir(exist_ok=True)
PHOTOS={'.jpg','.jpeg','.png','.heic','.heif','.webp','.gif','.tif','.tiff','.bmp','.dng','.cr2','.nef','.arw','.raf','.orf','.rw2','.pef','.srw','.avif'}
VIDEOS={'.mp4','.mov','.avi','.mkv','.wmv','.m4v','.mts','.m2ts','.3gp','.mpg','.mpeg','.webm','.vob','.flv','.ts'}
app=FastAPI(title='Photo Organizer v1.6')
lock=threading.RLock();stop=threading.Event();job={'running':False,'kind':'idle','processed':0,'errors':0,'current':''}
plans={}

def db():
 c=sqlite3.connect(DB,timeout=30);c.row_factory=sqlite3.Row;c.execute('PRAGMA busy_timeout=30000');return c

with db() as c:
 cols={x['name'] for x in c.execute('PRAGMA table_info(media)')}
 if cols and 'mtime' not in cols:c.execute('ALTER TABLE media RENAME TO legacy_media')
 c.executescript('''CREATE TABLE IF NOT EXISTS media(path TEXT PRIMARY KEY,kind TEXT,size INTEGER,mtime REAL,year INTEGER,month INTEGER,captured TEXT,width INTEGER,height INTEGER,phash TEXT,sha256 TEXT,blur REAL,blur_class TEXT,analyzed_size INTEGER,analyzed_mtime REAL,extension TEXT);
 CREATE TABLE IF NOT EXISTS operations(id TEXT PRIMARY KEY,created TEXT,action TEXT,status TEXT,manifest TEXT);CREATE INDEX IF NOT EXISTS ix_kind_year ON media(kind,year);''')
 if cols and 'mtime' not in cols:
  c.execute('INSERT OR IGNORE INTO media(path,kind,size,mtime,year,month) SELECT path,kind,size,modified,year,month FROM legacy_media')
  c.execute('DROP TABLE legacy_media')
 else:
  have={x['name'] for x in c.execute('PRAGMA table_info(media)')}
  for name,typ in [('extension','TEXT'),('captured','TEXT'),('width','INTEGER'),('height','INTEGER'),('phash','TEXT'),('sha256','TEXT'),('blur','REAL'),('blur_class','TEXT'),('analyzed_size','INTEGER'),('analyzed_mtime','REAL')]:
   if name not in have:c.execute(f'ALTER TABLE media ADD COLUMN {name} {typ}')

class ScanReq(BaseModel):paths:list[str];exclude_destinations:list[str]=[]
class PlanReq(BaseModel):destination:str;include_other:bool=False;overwrite:bool=True
class ExecuteReq(BaseModel):plan_id:str;confirm_backup:bool=False;confirm_move:bool=False
class UndoReq(BaseModel):operation_id:str

def classify(p):
 e=p.suffix.lower()
 return 'photo' if e in PHOTOS else 'video' if e in VIDEOS else 'other'

def capture_date(p):
 if p.suffix.lower() not in {'.jpg','.jpeg','.tif','.tiff','.webp','.png'}:return None
 try:
  with Image.open(p) as im:
   ex=im.getexif()
   for tag in (36867,36868,306):
    val=ex.get(tag)
    if val:
     try:return datetime.strptime(str(val)[:19],'%Y:%m:%d %H:%M:%S')
     except ValueError:pass
 except Exception:pass
 return None

def start(kind):
 with lock:
  if job['running']:raise HTTPException(409,'Another operation is running')
  job.update(running=True,kind=kind,processed=0,errors=0,current='');stop.clear()

def end():
 with lock:job.update(running=False,kind='idle',current='')

def run(fn,*args):
 try:fn(*args)
 except Exception:
  with lock:job['errors']+=1
 finally:end()

def tick(path,error=False):
 with lock:
  job['processed']+=1;job['current']=str(path)
  if error:job['errors']+=1

def scan_worker(roots,excluded):
 with db() as c:
  for root in roots:
   for folder,dirs,files in os.walk(root,onerror=lambda _:tick(folder,True)):
    if stop.is_set():return
    here=Path(folder).resolve()
    dirs[:]=[d for d in dirs if not any((here/d).resolve().is_relative_to(ex) for ex in excluded)]
    for filename in files:
     if stop.is_set():return
     p=Path(folder)/filename
     if any(p.resolve().is_relative_to(ex) for ex in excluded):continue
     try:
      st=p.stat()
      if not p.is_file():continue
      old=c.execute('SELECT size,mtime,captured FROM media WHERE path=?',(str(p),)).fetchone()
      date=datetime.fromisoformat(old['captured']) if old and old['captured'] and old['size']==st.st_size and old['mtime']==st.st_mtime else capture_date(p)
      when=date or datetime.fromtimestamp(st.st_mtime)
      c.execute('''INSERT INTO media(path,kind,size,mtime,year,month,captured,extension) VALUES(?,?,?,?,?,?,?,?)
      ON CONFLICT(path) DO UPDATE SET kind=excluded.kind,size=excluded.size,mtime=excluded.mtime,year=excluded.year,month=excluded.month,captured=excluded.captured,extension=excluded.extension''',
      (str(p),classify(p),st.st_size,st.st_mtime,when.year,when.month,date.isoformat() if date else None,p.suffix.lower()))
      c.commit();tick(p)
     except (OSError,ValueError):tick(p,True)

@app.post('/api/scan')
def scan(req:ScanReq):
 if not 1<=len(req.paths)<=20:raise HTTPException(400,'Choose 1-20 folders')
 roots=[]
 for raw in req.paths:
  p=Path(raw)
  if not p.is_dir():raise HTTPException(400,f'Folder missing: {raw}')
  roots.append(p.resolve())
 excluded=[Path(x).resolve() for x in req.exclude_destinations if x.strip()]
 start('scan');threading.Thread(target=run,args=(scan_worker,roots,excluded),daemon=True).start();return {'ok':True}

@app.get('/api/status')
def status():
 with lock:return dict(job)
@app.post('/api/stop')
def stop_job():stop.set();return {'ok':True}
@app.get('/api/stats')
def stats():
 with db() as c:
  rows=[dict(r) for r in c.execute('SELECT kind,COUNT(*) count,COALESCE(SUM(size),0) bytes FROM media GROUP BY kind')]
  years=[dict(r) for r in c.execute('SELECT kind,year,COUNT(*) count FROM media GROUP BY kind,year ORDER BY year DESC LIMIT 120')]
 return {'totals':rows,'years':years,'files':sum(x['count'] for x in rows)}
@app.get('/api/media')
def media(page:int=1,kind:str='',limit:int=40):
 if page<1 or not 1<=limit<=100 or kind not in ('','photo','video','other'):raise HTTPException(400)
 where=' WHERE kind=?' if kind else '';args=[kind] if kind else []
 with db() as c:
  total=c.execute('SELECT COUNT(*) FROM media'+where,args).fetchone()[0]
  rows=[dict(r) for r in c.execute('SELECT path,kind,size,year,month,captured,extension FROM media'+where+' ORDER BY year DESC,month DESC,path LIMIT ? OFFSET ?',args+[limit,(page-1)*limit])]
 return {'total':total,'items':rows}

def same_volume(src,dst):
 # Windows: different drive letters cannot be renamed atomically. Avoid copy+delete.
 if os.name=='nt':return Path(src).drive.lower()==Path(dst).drive.lower()
 # POSIX: device IDs, using nearest existing destination parent.
 p=Path(dst).parent
 while not p.exists() and p!=p.parent:p=p.parent
 return os.stat(src).st_dev==os.stat(p).st_dev

def proposed_target(dest,r):
 source=Path(r['path'])
 category={'photo':'Photos','video':'Videos','other':'Other'}[r['kind']]
 folder=dest/category/str(r['year'])
 if r['kind']=='other':folder=folder/(source.suffix.lower().lstrip('.') or 'no_extension')
 return folder/source.name

def build_plan(dest,include_other=False,overwrite=True):
 with db() as c:rows=c.execute('SELECT path,kind,size,mtime,year,month FROM media ORDER BY path').fetchall()
 entries=[];skipped={'missing':0,'other_excluded':0,'already_in_destination':0,'cross_volume':0,'target_exists':0}
 for r in rows:
  src=Path(r['path'])
  if r['kind']=='other':skipped['other_excluded']+=1;continue
  if not src.is_file():skipped['missing']+=1;continue
  if src.resolve().is_relative_to(dest):skipped['already_in_destination']+=1;continue
  target=proposed_target(dest,r)
  if not same_volume(src,target):skipped['cross_volume']+=1;continue
  if target.exists() and not overwrite:skipped['target_exists']+=1;continue
  st=src.stat()
  entries.append({'source':str(src),'target':str(target),'size':st.st_size,'mtime':st.st_mtime,'overwrite':target.exists()})
 return entries,skipped

@app.post('/api/plan')
def preview(req:PlanReq):
 with lock:
  if job['running']:raise HTTPException(409,'Wait for scan to finish')
 dest=Path(req.destination).expanduser().resolve()
 if dest==Path(dest.anchor):raise HTTPException(400,'Destination cannot be drive root')
 entries,skipped=build_plan(dest,False,req.overwrite)
 token=str(uuid.uuid4());plans[token]={'items':entries,'created':time.time()}
 return {'plan_id':token,'count':len(entries),'bytes':sum(x['size'] for x in entries),'skipped':skipped,'samples':entries[:50],
 'overwrite_count':sum(x['overwrite'] for x in entries), 'layout':'Photos/YYYY, Videos/YYYY (other files ignored)','mode':'MOVE ONLY; same-volume rename, no full-size copy'}

def move_worker(opid,entries):
 log=[]
 with db() as c:
  for item in entries:
   if stop.is_set():break
   src=Path(item['source']);dst=Path(item['target'])
   try:
    if not src.is_file():raise IOError('Source missing')
    st=src.stat()
    if st.st_size!=item['size'] or st.st_mtime!=item['mtime']:raise IOError('Source changed after preview')
    if not same_volume(src,dst):raise IOError('Cross-volume move blocked')
    dst.parent.mkdir(parents=True,exist_ok=True)
    # User-selected overwrite: atomic replacement on the same volume, without full-size copies.
    # A replaced target cannot be restored by undo; require an independent backup.
    overwritten=dst.exists()
    os.replace(src,dst)
    c.execute('DELETE FROM media WHERE path=?',(str(src),))
    when=datetime.fromtimestamp(st.st_mtime)
    c.execute('INSERT OR REPLACE INTO media(path,kind,size,mtime,year,month,extension) VALUES(?,?,?,?,?,?,?)',
      (str(dst),classify(dst),st.st_size,st.st_mtime,when.year,when.month,dst.suffix.lower()))
    log.append({'source':str(src),'target':str(dst),'status':'moved','overwritten':overwritten})
    tick(src)
   except Exception as e:
    log.append({'source':str(src),'target':str(dst),'status':'error','message':str(e)});tick(src,True)
   c.execute('UPDATE operations SET manifest=? WHERE id=?',(json.dumps(log),opid));c.commit()
  c.execute('UPDATE operations SET status=? WHERE id=?',('stopped' if stop.is_set() else 'completed',opid))

@app.post('/api/execute')
def execute(req:ExecuteReq):
 p=plans.get(req.plan_id)
 if not p or time.time()-p['created']>3600:raise HTTPException(404,'Plan expired; preview again')
 if not req.confirm_backup or not req.confirm_move:raise HTTPException(400,'Backup and move confirmation required')
 if not p['items']:raise HTTPException(400,'Nothing to move')
 start('move')
 opid=str(uuid.uuid4())
 with db() as c:c.execute('INSERT INTO operations VALUES(?,?,?,?,?)',(opid,datetime.now().isoformat(),'organize_move','running','[]'))
 threading.Thread(target=run,args=(move_worker,opid,p['items']),daemon=True).start()
 del plans[req.plan_id]
 return {'operation_id':opid}

@app.get('/api/operations')
def operations():
 with db() as c:rows=[dict(r) for r in c.execute('SELECT * FROM operations ORDER BY created DESC LIMIT 30')]
 return {'operations':[{'id':r['id'],'created':r['created'],'status':r['status'],'action':r['action'],'moved':sum(x['status']=='moved' for x in json.loads(r['manifest']))} for r in rows]}

@app.post('/api/undo')
def undo(req:UndoReq):
 with lock:
  if job['running']:raise HTTPException(409,'Wait for current job')
 with db() as c:
  row=c.execute('SELECT * FROM operations WHERE id=?',(req.operation_id,)).fetchone()
  if not row:raise HTTPException(404)
  restored=skipped=0
  for e in reversed(json.loads(row['manifest'])):
   if e['status']!='moved' or e.get('overwritten'):skipped+=1;continue
   src=Path(e['source']);dst=Path(e['target'])
   try:
    if not dst.is_file() or src.exists() or not same_volume(dst,src):skipped+=1;continue
    src.parent.mkdir(parents=True,exist_ok=True)
    os.rename(dst,src)
    st=src.stat();dt=datetime.fromtimestamp(st.st_mtime)
    c.execute('DELETE FROM media WHERE path=?',(str(dst),))
    c.execute('INSERT OR REPLACE INTO media(path,kind,size,mtime,year,month,extension) VALUES(?,?,?,?,?,?,?)',(str(src),classify(src),st.st_size,st.st_mtime,dt.year,dt.month,src.suffix.lower()))
    restored+=1
   except Exception:skipped+=1
  c.execute('UPDATE operations SET status=? WHERE id=?',(f'undo: restored {restored}; skipped {skipped}',req.operation_id))
 return {'restored':restored,'skipped':skipped}

@app.get('/')
def home():
 p=DIST/'index.html'
 if not p.is_file():raise HTTPException(503,'Build frontend first: npm run build')
 return FileResponse(p,media_type='text/html')
@app.get('/assets/{name}')
def asset(name:str):
 p=DIST/'assets'/name
 if not p.is_file():raise HTTPException(404)
 return FileResponse(p,media_type={'.js':'text/javascript','.css':'text/css'}.get(p.suffix,'application/octet-stream'))

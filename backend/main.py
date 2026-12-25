import os,sqlite3,threading,time,hashlib,uuid,json
from pathlib import Path
from datetime import datetime
from fastapi import FastAPI,HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel
from PIL import Image,ImageOps
import imagehash
ROOT=Path(__file__).resolve().parents[1]; DB=ROOT/'data/media.db'; DIST=ROOT/'frontend/dist';DB.parent.mkdir(exist_ok=True)
PHOTOS={'.jpg','.jpeg','.png','.heic','.heif','.webp','.gif','.tif','.tiff','.bmp','.dng','.cr2','.nef','.arw','.raf','.rw2','.avif'}
VIDEOS={'.mp4','.mov','.avi','.mkv','.wmv','.m4v','.mts','.m2ts','.3gp','.mpg','.mpeg','.webm','.vob'}
app=FastAPI(title='Photo Organizer v1.7'); lock=threading.RLock();stop=threading.Event();job={'running':False,'kind':'idle','processed':0,'errors':0}; plans={}
def db():
 c=sqlite3.connect(DB,timeout=30);c.row_factory=sqlite3.Row;return c
with db() as c:
 old={r['name'] for r in c.execute('PRAGMA table_info(media)')}
 if old and 'mtime' not in old:c.execute('ALTER TABLE media RENAME TO media_old')
 c.executescript('CREATE TABLE IF NOT EXISTS media(path TEXT PRIMARY KEY,kind TEXT,size INTEGER,mtime REAL,year INTEGER,month INTEGER,captured TEXT,extension TEXT,phash TEXT,width INTEGER,height INTEGER);CREATE TABLE IF NOT EXISTS operations(id TEXT PRIMARY KEY,created TEXT,status TEXT,manifest TEXT);CREATE INDEX IF NOT EXISTS ix_phash ON media(phash);')
 if old and 'mtime' not in old:
  c.execute('INSERT OR IGNORE INTO media(path,kind,size,mtime,year,month) SELECT path,kind,size,modified,year,month FROM media_old');c.execute('DROP TABLE media_old')
 else:
  for name,typ in [('captured','TEXT'),('extension','TEXT'),('phash','TEXT'),('width','INTEGER'),('height','INTEGER')]:
   if name not in old and old:c.execute(f'ALTER TABLE media ADD COLUMN {name} {typ}')
class ScanReq(BaseModel):paths:list[str];exclude_destinations:list[str]=[]
class PlanReq(BaseModel):keep:str;review_folder:str;members:list[str]
class ExecuteReq(BaseModel):plan_id:str;confirm_backup:bool=False
class UndoReq(BaseModel):operation_id:str

def classify(p):return 'photo' if p.suffix.lower() in PHOTOS else 'video' if p.suffix.lower() in VIDEOS else None

def captured(p):
 # Never use modification date as a substitute for capture date.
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

def run(fn,*args):
 try:fn(*args)
 except Exception:
  with lock:job['errors']+=1
 finally:
  with lock:job.update(running=False,kind='idle')
def start(kind,fn,*args):
 with lock:
  if job['running']:raise HTTPException(409,'Another operation is running')
  job.update(running=True,kind=kind,processed=0,errors=0);stop.clear()
 threading.Thread(target=run,args=(fn,*args),daemon=True).start();return {'ok':True}
def tick(error=False):
 with lock:
  job['processed']+=1
  if error:job['errors']+=1

def scan_worker(roots,exclusions):
 with db() as c:
  for root in roots:
   for folder,dirs,files in os.walk(root):
    if stop.is_set():return
    here=Path(folder).resolve()
    dirs[:]=[d for d in dirs if not any((here/d).resolve().is_relative_to(ex) for ex in exclusions)]
    for name in files:
     if stop.is_set():return
     p=Path(folder)/name;kind=classify(p)
     if not kind or any(p.resolve().is_relative_to(ex) for ex in exclusions):continue
     try:
      st=p.stat();old=c.execute('SELECT size,mtime,captured,phash,width,height FROM media WHERE path=?',(str(p),)).fetchone()
      unchanged=old and old['size']==st.st_size and old['mtime']==st.st_mtime
      cap=old['captured'] if unchanged else captured(p)
      # Unknown dates stay NULL; never silently classify as current year.
      year=datetime.fromisoformat(cap).year if cap else None
      month=datetime.fromisoformat(cap).month if cap else None
      ph=old['phash'] if unchanged else None;w=old['width'] if unchanged else None;h=old['height'] if unchanged else None
      c.execute('INSERT INTO media(path,kind,size,mtime,year,month,captured,extension,phash,width,height) VALUES (?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(path) DO UPDATE SET kind=excluded.kind,size=excluded.size,mtime=excluded.mtime,year=excluded.year,month=excluded.month,captured=excluded.captured,extension=excluded.extension,phash=excluded.phash,width=excluded.width,height=excluded.height',(str(p),kind,st.st_size,st.st_mtime,year,month,cap,p.suffix.lower(),ph,w,h));c.commit();tick()
     except Exception:tick(True)

def hash_worker():
 with db() as c:
  rows=c.execute("SELECT path,size,mtime,phash FROM media WHERE kind='photo'").fetchall()
  for r in rows:
   if stop.is_set():return
   try:
    p=Path(r['path']);st=p.stat()
    if r['phash'] and st.st_size==r['size'] and st.st_mtime==r['mtime']:tick();continue
    with Image.open(p) as im:
     im=ImageOps.exif_transpose(im);w,h=im.size;im.thumbnail((512,512));ph=str(imagehash.phash(im.convert('RGB')))
    c.execute('UPDATE media SET phash=?,width=?,height=?,size=?,mtime=? WHERE path=?',(ph,w,h,st.st_size,st.st_mtime,str(p)));c.commit();tick()
   except Exception:tick(True)
@app.post('/api/scan')
def scan(req:ScanReq):
 if not 1<=len(req.paths)<=20:raise HTTPException(400,'Choose 1-20 folders')
 roots=[Path(x).resolve() for x in req.paths]
 if any(not p.is_dir() for p in roots):raise HTTPException(400,'Source folder missing')
 return start('scan',scan_worker,roots,[Path(x).resolve() for x in req.exclude_destinations if x.strip()])
@app.post('/api/analyze')
def analyze():return start('pHash',hash_worker)
@app.post('/api/stop')
def stop_job():stop.set();return {'ok':True}
@app.get('/api/status')
def status():return dict(job)
@app.get('/api/stats')
def stats():
 with db() as c:
  return {'files':c.execute('SELECT COUNT(*) FROM media').fetchone()[0],'unknown_dates':c.execute('SELECT COUNT(*) FROM media WHERE year IS NULL').fetchone()[0],'hashed':c.execute('SELECT COUNT(*) FROM media WHERE phash IS NOT NULL').fetchone()[0]}
@app.get('/api/media')
def media(page:int=1,kind:str='',limit:int=48):
 if page<1 or limit<1 or limit>100 or kind not in ('','photo','video'):raise HTTPException(400)
 where=' WHERE kind=?' if kind else '';args=[kind] if kind else []
 with db() as c:
  count=c.execute('SELECT COUNT(*) FROM media'+where,args).fetchone()[0]
  rows=[dict(x) for x in c.execute('SELECT path,kind,year,month,captured,size FROM media'+where+' ORDER BY year DESC,path LIMIT ? OFFSET ?',args+[limit,(page-1)*limit])]
 return {'total':count,'items':rows}
@app.get('/api/near')
def near(path:str,distance:int=8,limit:int=80):
 if not 0<=distance<=20 or not 1<=limit<=150:raise HTTPException(400)
 with db() as c:
  source=c.execute('SELECT path,phash,width,height FROM media WHERE path=?',(path,)).fetchone()
  if not source or not source['phash']:raise HTTPException(404,'Photo not analyzed yet')
  rows=c.execute('SELECT path,phash,width,height FROM media WHERE phash IS NOT NULL').fetchall()
 result=[];target=int(source['phash'],16)
 for r in rows:
  d=(target^int(r['phash'],16)).bit_count()
  if d<=distance:result.append({'path':r['path'],'distance':d,'width':r['width'],'height':r['height']})
 result.sort(key=lambda x:(x['distance'],x['path']))
 return {'items':result[:limit],'total_candidates':len(result),'note':'pHash similarity is approximate. Inspect each image.'}
@app.get('/api/thumbnail')
def thumbnail(path:str):
 with db() as c:r=c.execute('SELECT kind FROM media WHERE path=?',(path,)).fetchone()
 if not r or r['kind']!='photo':raise HTTPException(404)
 p=Path(path)
 if not p.is_file():raise HTTPException(404)
 folder=ROOT/'data/thumbs';folder.mkdir(exist_ok=True);st=p.stat();name=hashlib.sha256(f'{path}|{st.st_size}|{st.st_mtime}'.encode()).hexdigest()+'.jpg';out=folder/name
 if not out.exists():
  try:
   with Image.open(p) as im:
    im=ImageOps.exif_transpose(im);im.thumbnail((480,480));im.convert('RGB').save(out,'JPEG',quality=82)
  except Exception:raise HTTPException(415,'Unsupported image codec')
 return FileResponse(out,media_type='image/jpeg')

def same_volume(a,b):
 if os.name=='nt':return Path(a).drive.lower()==Path(b).drive.lower()
 p=Path(b).parent
 while not p.exists() and p!=p.parent:p=p.parent
 return os.stat(a).st_dev==os.stat(p).st_dev
@app.post('/api/review/plan')
def plan(req:PlanReq):
 with lock:
  if job['running']:raise HTTPException(409,'Wait for analysis to finish')
 if req.keep not in req.members or len(set(req.members))!=len(req.members):raise HTTPException(400,'Choose one keep photo from the selected group')
 dest=Path(req.review_folder).resolve()
 if dest==Path(dest.anchor):raise HTTPException(400,'Choose a review subfolder')
 with db() as c:
  for path in req.members:
   r=c.execute('SELECT kind FROM media WHERE path=?',(path,)).fetchone()
   if not r or r['kind']!='photo':raise HTTPException(400,'All selections must be indexed photos')
 entries=[]
 for raw in req.members:
  if raw==req.keep:continue
  src=Path(raw)
  if not src.is_file():continue
  if src.resolve().is_relative_to(dest):continue
  name=hashlib.sha256(str(src).encode()).hexdigest()[:12]+'_'+src.name
  target=dest/'Similar_Review'/name
  if target.exists() or not same_volume(src,target):raise HTTPException(400,'Destination exists or is on another drive: '+str(src))
  st=src.stat();entries.append({'source':str(src),'target':str(target),'size':st.st_size,'mtime':st.st_mtime})
 token=str(uuid.uuid4());plans[token]={'items':entries,'created':time.time()}
 return {'plan_id':token,'count':len(entries),'samples':entries[:100],'keep':req.keep,'mode':'Move only; no delete, no overwrite; same drive'}
def move_worker(opid,entries):
 logs=[]
 with db() as c:
  for e in entries:
   if stop.is_set():break
   src=Path(e['source']);dst=Path(e['target'])
   try:
    st=src.stat()
    if st.st_size!=e['size'] or st.st_mtime!=e['mtime'] or dst.exists() or not same_volume(src,dst):raise IOError('Source changed, destination exists, or cross-drive move')
    dst.parent.mkdir(parents=True,exist_ok=True);os.rename(src,dst)
    c.execute('UPDATE media SET path=? WHERE path=?',(str(dst),str(src)))
    logs.append({**e,'status':'moved'});tick()
   except Exception as ex:logs.append({**e,'status':'error','message':str(ex)});tick(True)
   c.execute('UPDATE operations SET manifest=? WHERE id=?',(json.dumps(logs),opid));c.commit()
  c.execute('UPDATE operations SET status=? WHERE id=?',('stopped' if stop.is_set() else 'completed',opid))
@app.post('/api/review/execute')
def execute(req:ExecuteReq):
 p=plans.get(req.plan_id)
 if not p or time.time()-p['created']>3600:raise HTTPException(404,'Plan expired')
 if not req.confirm_backup:raise HTTPException(400,'Confirm independent backup')
 if not p['items']:raise HTTPException(400,'No photos selected for review')
 with lock:
  if job['running']:raise HTTPException(409)
  job.update(running=True,kind='move-to-review',processed=0,errors=0);stop.clear()
 opid=str(uuid.uuid4())
 with db() as c:c.execute('INSERT INTO operations VALUES (?,?,?,?)',(opid,datetime.now().isoformat(),'running','[]'))
 threading.Thread(target=run,args=(move_worker,opid,p['items']),daemon=True).start();del plans[req.plan_id]
 return {'operation_id':opid}
@app.get('/api/operations')
def operations():
 with db() as c:return {'items':[dict(r) for r in c.execute('SELECT id,created,status FROM operations ORDER BY created DESC LIMIT 30')]}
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

from . import legacy_features  # register independently selectable legacy feature endpoints

"""Photo Organizer v1.9: complete local-first media manager with structured diagnostics."""
import os,sqlite3,threading,time,uuid,json,hashlib,logging,traceback
from datetime import datetime
from pathlib import Path
from fastapi import FastAPI,HTTPException,Request
from fastapi.responses import FileResponse,JSONResponse
from pydantic import BaseModel
from PIL import Image,ImageOps,ImageFilter
import imagehash
ROOT=Path(__file__).resolve().parents[1];DATA=ROOT/'data';DATA.mkdir(exist_ok=True);DB=DATA/'media.db';DIST=ROOT/'frontend/dist'
PHOTOS={'.jpg','.jpeg','.png','.heic','.heif','.webp','.gif','.tif','.tiff','.bmp','.dng','.cr2','.nef','.arw','.raf','.rw2','.avif'}
VIDEOS={'.mp4','.mov','.avi','.mkv','.wmv','.m4v','.mts','.m2ts','.3gp','.mpg','.mpeg','.webm','.vob'}
app=FastAPI(title='Photo Organizer v1.9');lock=threading.RLock();stop=threading.Event();job=dict(running=False,kind='idle',processed=0,errors=0);plans={}
logging.basicConfig(level=logging.INFO)
def db():
 c=sqlite3.connect(DB,timeout=30);c.row_factory=sqlite3.Row;c.execute('PRAGMA busy_timeout=30000');return c
with db() as c:
 cols={r['name'] for r in c.execute('PRAGMA table_info(media)')}
 if cols and 'mtime' not in cols:c.execute('ALTER TABLE media RENAME TO legacy_media')
 c.executescript('''CREATE TABLE IF NOT EXISTS media(path TEXT PRIMARY KEY,kind TEXT,size INTEGER,mtime REAL,year INTEGER,month INTEGER,captured TEXT,extension TEXT,phash TEXT,width INTEGER,height INTEGER,sha256 TEXT,blur REAL);CREATE TABLE IF NOT EXISTS operations(id TEXT PRIMARY KEY,created TEXT,action TEXT,status TEXT,manifest TEXT);CREATE INDEX IF NOT EXISTS ix_year ON media(year,kind);''')
 if cols and 'mtime' not in cols:
  c.execute('INSERT OR IGNORE INTO media(path,kind,size,mtime,year,month) SELECT path,kind,size,modified,year,month FROM legacy_media');c.execute('DROP TABLE legacy_media')
 else:
  for name,typ in [('captured','TEXT'),('extension','TEXT'),('phash','TEXT'),('width','INTEGER'),('height','INTEGER'),('sha256','TEXT'),('blur','REAL')]:
   if cols and name not in cols:c.execute(f'ALTER TABLE media ADD COLUMN {name} {typ}')

@app.middleware('http')
async def error_middleware(request:Request,call_next):
 rid=uuid.uuid4().hex[:12]
 try:
  response=await call_next(request);response.headers['X-Request-ID']=rid;return response
 except Exception as e:
  logging.exception('Request ID %s: %s %s',rid,request.method,request.url.path)
  return JSONResponse(status_code=500,content={'error':{'code':'INTERNAL_SERVER_ERROR','message':'Server error. See Windows console traceback.','request_id':rid,'path':request.url.path,'method':request.method}},headers={'X-Request-ID':rid})
@app.get('/api/diagnostics/health')
def health():return {'ok':True,'version':'1.9'}
class ScanReq(BaseModel):paths:list[str];exclude_destinations:list[str]=[]
class FeatureReq(BaseModel):destination:str;overwrite:bool=False;threshold:float=40
class ReviewReq(BaseModel):keep:str;members:list[str];destination:str
class ExecuteReq(BaseModel):plan_id:str;confirm_backup:bool=False;confirm_overwrite:bool=False
class UndoReq(BaseModel):operation_id:str

def classify(p):return 'photo' if p.suffix.lower() in PHOTOS else 'video' if p.suffix.lower() in VIDEOS else None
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

def tick(error=False):
 with lock:
  job['processed']+=1
  if error:job['errors']+=1

def run(fn,*args):
 try:fn(*args)
 except Exception:logging.exception('Background job failed');tick(True)
 finally:
  with lock:job.update(running=False,kind='idle')
def start(kind,fn,*args):
 with lock:
  if job['running']:raise HTTPException(409,'Another operation is running')
  job.update(running=True,kind=kind,processed=0,errors=0);stop.clear()
 threading.Thread(target=run,args=(fn,*args),daemon=True).start();return {'ok':True}
def scan_worker(roots,excluded):
 with db() as c:
  for root in roots:
   for folder,dirs,files in os.walk(root):
    if stop.is_set():return
    here=Path(folder).resolve();dirs[:]=[d for d in dirs if not any((here/d).resolve().is_relative_to(ex) for ex in excluded)]
    for name in files:
     if stop.is_set():return
     p=Path(folder)/name;kind=classify(p)
     if not kind or any(p.resolve().is_relative_to(ex) for ex in excluded):continue
     try:
      st=p.stat();old=c.execute('SELECT * FROM media WHERE path=?',(str(p),)).fetchone();same=old and old['size']==st.st_size and old['mtime']==st.st_mtime
      date=old['captured'] if same else capture(p);dt=datetime.fromisoformat(date) if date else None
      c.execute('''INSERT INTO media(path,kind,size,mtime,year,month,captured,extension,phash,width,height,sha256,blur) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(path) DO UPDATE SET kind=excluded.kind,size=excluded.size,mtime=excluded.mtime,year=excluded.year,month=excluded.month,captured=excluded.captured,extension=excluded.extension,phash=excluded.phash,width=excluded.width,height=excluded.height,sha256=excluded.sha256,blur=excluded.blur''',
       (str(p),kind,st.st_size,st.st_mtime,dt.year if dt else None,dt.month if dt else None,date,p.suffix.lower(),old['phash'] if same else None,old['width'] if same else None,old['height'] if same else None,old['sha256'] if same else None,old['blur'] if same else None));c.commit();tick()
     except Exception:logging.exception('Scan failed: %s',p);tick(True)
def sha(p):
 h=hashlib.sha256()
 with open(p,'rb') as f:
  for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
 return h.hexdigest()
def blur_score(im):
 import numpy as np
 im=ImageOps.grayscale(im);im.thumbnail((800,800));a=np.asarray(im,dtype=np.float32)
 if min(a.shape)<3:return 0.0
 lap=-4*a[1:-1,1:-1]+a[:-2,1:-1]+a[2:,1:-1]+a[1:-1,:-2]+a[1:-1,2:]
 return float(lap.var())
def analysis_worker(mode):
 with db() as c:
  rows=c.execute("SELECT path,kind,size,mtime FROM media WHERE kind='photo'" if mode in ('similar','blur') else 'SELECT path,kind,size,mtime FROM media WHERE size IN (SELECT size FROM media GROUP BY size HAVING COUNT(*)>1)').fetchall()
  for r in rows:
   if stop.is_set():return
   p=Path(r['path'])
   try:
    if mode=='duplicates':c.execute('UPDATE media SET sha256=? WHERE path=?',(sha(p),str(p)))
    else:
     with Image.open(p) as im:
      im=ImageOps.exif_transpose(im);w,h=im.size
      if mode=='similar':im.thumbnail((512,512));c.execute('UPDATE media SET phash=?,width=?,height=? WHERE path=?',(str(imagehash.phash(im.convert('RGB'))),w,h,str(p)))
      else:c.execute('UPDATE media SET blur=? WHERE path=?',(blur_score(im),str(p)))
    c.commit();tick()
   except Exception:logging.exception('%s failed: %s',mode,p);tick(True)
@app.post('/api/scan')
def scan(req:ScanReq):
 if not 1<=len(req.paths)<=20:raise HTTPException(400,'Choose 1-20 source folders')
 roots=[Path(x).resolve() for x in req.paths]
 if any(not p.is_dir() for p in roots):raise HTTPException(400,'Source folder not found')
 return start('scan',scan_worker,roots,[Path(x).resolve() for x in req.exclude_destinations if x.strip()])
@app.post('/api/analyze/{mode}')
def analyze(mode:str):
 if mode not in ('similar','duplicates','blur'):raise HTTPException(400)
 return start(mode,analysis_worker,mode)
@app.post('/api/stop')
def stop_job():stop.set();return {'ok':True}
@app.get('/api/status')
def status():return dict(job)
@app.get('/api/stats')
def stats():
 with db() as c:return {'files':c.execute('SELECT COUNT(*) FROM media').fetchone()[0],'unknown':c.execute('SELECT COUNT(*) FROM media WHERE year IS NULL').fetchone()[0],'similar_indexed':c.execute('SELECT COUNT(*) FROM media WHERE phash IS NOT NULL').fetchone()[0]}
@app.get('/api/media')
def media(page:int=1,kind:str='',limit:int=48):
 if page<1 or limit<1 or limit>100 or kind not in ('','photo','video'):raise HTTPException(400)
 w=' WHERE kind=?' if kind else '';args=[kind] if kind else []
 with db() as c:return {'total':c.execute('SELECT COUNT(*) FROM media'+w,args).fetchone()[0],'items':[dict(r) for r in c.execute('SELECT path,kind,size,captured,year,month,blur FROM media'+w+' ORDER BY year DESC,path LIMIT ? OFFSET ?',args+[limit,(page-1)*limit])]}
@app.get('/api/near')
def near(path:str,distance:int=8):
 if not 0<=distance<=20:raise HTTPException(400)
 with db() as c:
  src=c.execute('SELECT phash FROM media WHERE path=?',(path,)).fetchone()
  if not src or not src['phash']:raise HTTPException(404,'Run pHash analysis first')
  rows=c.execute('SELECT path,phash,width,height FROM media WHERE phash IS NOT NULL').fetchall()
 matches=[];h=int(src['phash'],16)
 for r in rows:
  d=(h^int(r['phash'],16)).bit_count()
  if d<=distance:matches.append({'path':r['path'],'distance':d,'width':r['width'],'height':r['height']})
 return {'items':sorted(matches,key=lambda x:(x['distance'],x['path']))[:80]}
@app.get('/api/duplicates')
def duplicates():
 with db() as c:
  groups=[]
  for r in c.execute('SELECT sha256,COUNT(*) n,MAX(size) size FROM media WHERE sha256 IS NOT NULL GROUP BY sha256 HAVING COUNT(*)>1 ORDER BY (COUNT(*)-1)*MAX(size) DESC LIMIT 100'):
   groups.append({'paths':[x[0] for x in c.execute('SELECT path FROM media WHERE sha256=?',(r['sha256'],))],'saving':(r['n']-1)*r['size']})
 return {'groups':groups}
@app.get('/api/blur')
def blur():
 with db() as c:return {'items':[dict(r) for r in c.execute('SELECT path,blur FROM media WHERE blur IS NOT NULL ORDER BY blur LIMIT 100')]}
@app.get('/api/thumbnail')
def thumbnail(path:str):
 with db() as c:r=c.execute('SELECT kind FROM media WHERE path=?',(path,)).fetchone()
 if not r or r['kind']!='photo':raise HTTPException(404)
 p=Path(path)
 if not p.is_file():raise HTTPException(404)
 cache=DATA/'thumbs';cache.mkdir(exist_ok=True);st=p.stat();out=cache/(hashlib.sha256(f'{path}|{st.st_mtime}|{st.st_size}'.encode()).hexdigest()+'.jpg')
 if not out.exists():
  try:
   with Image.open(p) as im:im=ImageOps.exif_transpose(im);im.thumbnail((480,480));im.convert('RGB').save(out,'JPEG',quality=82)
  except Exception:raise HTTPException(415,'Unsupported photo codec')
 return FileResponse(out,media_type='image/jpeg')
def same_volume(src,dst):
 if os.name=='nt':return Path(src).drive.lower()==Path(dst).drive.lower()
 p=Path(dst).parent
 while not p.exists() and p!=p.parent:p=p.parent
 return os.stat(src).st_dev==os.stat(p).st_dev

def build_plan(action,dest,overwrite,threshold,keep,members):
 if dest==Path(dest.anchor):raise HTTPException(400,'Destination cannot be drive root')
 with db() as c:
  if action=='organize':
   rows=c.execute('SELECT path,kind,year FROM media').fetchall()
   sources=[(r['path'],dest/('Photos' if r['kind']=='photo' else 'Videos')/(str(r['year']) if r['year'] else 'Unknown_Date')/Path(r['path']).name) for r in rows]
  elif action=='similar_review':
   if keep not in members:raise HTTPException(400,'Keeper must be in selected group')
   sources=[(p,dest/'Similar_Review'/(hashlib.sha256(p.encode()).hexdigest()[:12]+'_'+Path(p).name)) for p in members if p!=keep]
  elif action=='duplicate_review':
   sources=[]
   for r in c.execute('SELECT sha256 FROM media WHERE sha256 IS NOT NULL GROUP BY sha256 HAVING COUNT(*)>1'):
    ps=[x[0] for x in c.execute('SELECT path FROM media WHERE sha256=? ORDER BY path',(r[0],))]
    sources.extend((p,dest/'Review_Duplicates'/(hashlib.sha256(p.encode()).hexdigest()[:12]+'_'+Path(p).name)) for p in ps[1:])
  elif action=='blur_review':sources=[(r['path'],dest/'Ready_For_Deletion'/'Blurry'/(hashlib.sha256(r['path'].encode()).hexdigest()[:12]+'_'+Path(r['path']).name)) for r in c.execute('SELECT path FROM media WHERE blur IS NOT NULL AND blur<?',(threshold,))]
  else:raise HTTPException(400,'Unknown action')
 entries=[];skipped=0
 for raw,dst in sources:
  src=Path(raw)
  if not src.is_file() or src.resolve().is_relative_to(dest) or not same_volume(src,dst):skipped+=1;continue
  if dst.exists() and not overwrite:skipped+=1;continue
  st=src.stat();entries.append({'source':str(src),'target':str(dst),'size':st.st_size,'mtime':st.st_mtime,'overwrite':dst.exists()})
 return entries,skipped
class PlanReq(BaseModel):action:str;destination:str;overwrite:bool=False;threshold:float=40;keep:str='';members:list[str]=[]
class ExecuteReq(BaseModel):plan_id:str;confirm_backup:bool=False;confirm_overwrite:bool=False
@app.post('/api/plan')
def plan(req:PlanReq):
 if job['running']:raise HTTPException(409,'Wait for current job')
 entries,skipped=build_plan(req.action,Path(req.destination).resolve(),req.overwrite,req.threshold,req.keep,req.members)
 token=uuid.uuid4().hex;plans[token]={'items':entries,'created':time.time(),'action':req.action}
 return {'plan_id':token,'count':len(entries),'skipped':skipped,'overwrite_count':sum(x['overwrite'] for x in entries),'samples':entries[:50]}
def move_worker(opid,entries):
 log=[]
 with db() as c:
  for e in entries:
   if stop.is_set():break
   src=Path(e['source']);dst=Path(e['target'])
   try:
    st=src.stat()
    if st.st_size!=e['size'] or st.st_mtime!=e['mtime'] or not same_volume(src,dst):raise IOError('Source changed or cross-volume')
    dst.parent.mkdir(parents=True,exist_ok=True)
    if dst.exists() and not e['overwrite']:raise FileExistsError(str(dst))
    os.replace(src,dst)
    c.execute('DELETE FROM media WHERE path=?',(str(dst),))
    c.execute('UPDATE media SET path=? WHERE path=?',(str(dst),str(src)))
    log.append({**e,'status':'moved'});tick()
   except Exception as ex:logging.exception('Move failed: %s',src);log.append({**e,'status':'error','message':str(ex)});tick(True)
   c.execute('UPDATE operations SET manifest=? WHERE id=?',(json.dumps(log),opid));c.commit()
  c.execute('UPDATE operations SET status=? WHERE id=?',('stopped' if stop.is_set() else 'completed',opid))
@app.post('/api/execute')
def execute(req:ExecuteReq):
 p=plans.get(req.plan_id)
 if not p or time.time()-p['created']>3600:raise HTTPException(404,'Plan expired')
 if not req.confirm_backup:raise HTTPException(400,'Confirm independent backup')
 if any(x['overwrite'] for x in p['items']) and not req.confirm_overwrite:raise HTTPException(400,'Confirm irreversible overwrite')
 if not p['items']:raise HTTPException(400,'Nothing to move')
 opid=uuid.uuid4().hex
 with db() as c:c.execute('INSERT INTO operations VALUES(?,?,?,?,?)',(opid,datetime.now().isoformat(),p['action'],'running','[]'))
 result=start('move',move_worker,opid,p['items']);del plans[req.plan_id]
 return {'operation_id':opid}
@app.get('/api/operations')
def operations():
 with db() as c:return {'items':[dict(r) for r in c.execute('SELECT id,created,action,status,manifest FROM operations ORDER BY created DESC LIMIT 30')]}
class RepairReq(BaseModel):destination:str;threshold:float=40
def repair_worker(dest,threshold):
 with db() as c:rows=c.execute('SELECT path FROM media WHERE blur IS NOT NULL AND blur<?',(threshold,)).fetchall()
 for r in rows:
  if stop.is_set():return
  p=Path(r['path']);out=dest/'Repaired'/(hashlib.sha256(str(p).encode()).hexdigest()[:12]+'_'+p.stem+'.jpg')
  try:
   if out.exists():tick();continue
   out.parent.mkdir(parents=True,exist_ok=True)
   with Image.open(p) as im:ImageOps.exif_transpose(im).convert('RGB').filter(ImageFilter.UnsharpMask(radius=2,percent=135,threshold=3)).save(out,'JPEG',quality=94)
   tick()
  except Exception:logging.exception('Repair failed: %s',p);tick(True)
@app.post('/api/repair')
def repair(req:RepairReq):return start('repair copies',repair_worker,Path(req.destination).resolve(),req.threshold)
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

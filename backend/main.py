"""Local-first photo organizer. Originals are only moved by explicit quarantine action."""
import hashlib, json, os, shutil, sqlite3, threading, time, uuid
from datetime import datetime
from pathlib import Path
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel
from PIL import Image, ImageFilter, ImageOps, ImageStat
import imagehash

ROOT=Path(__file__).resolve().parents[1]
DATA=ROOT/'data';DATA.mkdir(exist_ok=True)
DB=DATA/'media.db';DIST=ROOT/'frontend'/'dist'
PHOTOS={'.jpg','.jpeg','.png','.webp','.tif','.tiff','.bmp','.heic','.heif','.dng','.cr2','.nef','.arw'}
VIDEOS={'.mp4','.mov','.avi','.mkv','.wmv','.m4v','.mts','.3gp','.mpg','.mpeg'}
app=FastAPI(title='Photo Organizer Milestones 1-5')
lock=threading.RLock();stop=threading.Event()
state=dict(running=False,kind='idle',processed=0,total=0,errors=0,current='')
plans={}

def db():
 c=sqlite3.connect(DB,timeout=30);c.row_factory=sqlite3.Row;c.execute('PRAGMA busy_timeout=30000');return c

with db() as c:
 cols={x['name'] for x in c.execute('PRAGMA table_info(media)')}
 if cols and 'mtime' not in cols:c.execute('ALTER TABLE media RENAME TO legacy_media')
 c.executescript('''CREATE TABLE IF NOT EXISTS media(path TEXT PRIMARY KEY,kind TEXT,size INTEGER,mtime REAL,year INTEGER,month INTEGER,captured TEXT,width INTEGER,height INTEGER,phash TEXT,sha256 TEXT,blur REAL,blur_class TEXT,analyzed_size INTEGER,analyzed_mtime REAL);
 CREATE INDEX IF NOT EXISTS ix_size ON media(size);CREATE INDEX IF NOT EXISTS ix_sha ON media(sha256);
 CREATE TABLE IF NOT EXISTS operations(id TEXT PRIMARY KEY,created TEXT,action TEXT,status TEXT,manifest TEXT);''')
 if cols and 'mtime' not in cols:
  old={x['name'] for x in c.execute('PRAGMA table_info(legacy_media)')}
  mod='modified' if 'modified' in old else 'mtime'
  c.execute(f'INSERT OR IGNORE INTO media(path,kind,size,mtime,year,month) SELECT path,kind,size,{mod},year,month FROM legacy_media')
  c.execute('DROP TABLE legacy_media')
 else:
  existing={x['name'] for x in c.execute('PRAGMA table_info(media)')}
  for col,typ in [('blur','REAL'),('blur_class','TEXT'),('analyzed_size','INTEGER'),('analyzed_mtime','REAL'),('captured','TEXT'),('width','INTEGER'),('height','INTEGER'),('phash','TEXT'),('sha256','TEXT')]:
   if col not in existing:c.execute(f'ALTER TABLE media ADD COLUMN {col} {typ}')

class Paths(BaseModel):paths:list[str]
class PlanReq(BaseModel):action:str;destination:str;blur_threshold:float=60
class ExecuteReq(BaseModel):plan_id:str;confirm_backup:bool=False;confirm_move:bool=False
class UndoReq(BaseModel):operation_id:str

def begin(kind):
 with lock:
  if state['running']:raise HTTPException(409,'Another job is running')
  state.update(running=True,kind=kind,processed=0,total=0,errors=0,current='');stop.clear()

def tick(p='',error=False):
 with lock:
  state['processed']+=1;state['current']=str(p)
  if error:state['errors']+=1

def launch(kind,fn,*args):
 begin(kind);threading.Thread(target=run_job,args=(fn,args),daemon=True).start();return {'ok':True}

def run_job(fn,args):
 try:fn(*args)
 except Exception:
  with lock:state['errors']+=1
 finally:
  with lock:state.update(running=False,kind='idle',current='')

def scan_worker(roots):
 with db() as c:
  for root in roots:
   for folder,dirs,files in os.walk(root,onerror=lambda e:tick(error=True)):
    if stop.is_set():return
    for name in files:
     if stop.is_set():return
     p=Path(folder)/name
     if p.suffix.lower() not in PHOTOS|VIDEOS:continue
     try:
      st=p.stat();d=datetime.fromtimestamp(st.st_mtime)
      c.execute('''INSERT INTO media(path,kind,size,mtime,year,month) VALUES(?,?,?,?,?,?) ON CONFLICT(path) DO UPDATE SET kind=excluded.kind,size=excluded.size,mtime=excluded.mtime,year=excluded.year,month=excluded.month,
       sha256=CASE WHEN media.size=excluded.size AND media.mtime=excluded.mtime THEN media.sha256 ELSE NULL END,
       phash=CASE WHEN media.size=excluded.size AND media.mtime=excluded.mtime THEN media.phash ELSE NULL END,
       blur=CASE WHEN media.size=excluded.size AND media.mtime=excluded.mtime THEN media.blur ELSE NULL END''',
       (str(p),'photo' if p.suffix.lower() in PHOTOS else 'video',st.st_size,st.st_mtime,d.year,d.month))
      c.commit();tick(p)
     except (OSError,ValueError):tick(p,True)

def capture(im):
 try:
  ex=im.getexif()
  for tag in (36867,36868,306):
   val=ex.get(tag)
   if val:
    try:return datetime.strptime(str(val)[:19],'%Y:%m:%d %H:%M:%S').isoformat()
    except ValueError:pass
 except Exception:pass
 return None

def blur_score(im):
 # Variance of a simple discrete Laplacian; use fixed-scale luminance for comparability.
 gray=ImageOps.grayscale(im);gray.thumbnail((800,800))
 import numpy as np
 a=np.asarray(gray,dtype=np.float32)
 if min(a.shape)<3:return 0.0
 lap=-4*a[1:-1,1:-1]+a[:-2,1:-1]+a[2:,1:-1]+a[1:-1,:-2]+a[1:-1,2:]
 return float(lap.var())

def analyze_worker():
 with db() as c:
  rows=c.execute("SELECT * FROM media WHERE kind='photo'").fetchall()
  with lock:state['total']=len(rows)
  for r in rows:
   if stop.is_set():return
   p=Path(r['path'])
   try:
    st=p.stat()
    if r['blur'] is not None and r['analyzed_size']==st.st_size and r['analyzed_mtime']==st.st_mtime:tick(p);continue
    with Image.open(p) as im:
     date=capture(im);w,h=im.size
     img=ImageOps.exif_transpose(im).convert('RGB')
     score=blur_score(img)
     img.thumbnail((512,512));ph=str(imagehash.phash(img))
    d=datetime.fromisoformat(date) if date else datetime.fromtimestamp(st.st_mtime)
    c.execute('UPDATE media SET captured=?,width=?,height=?,phash=?,blur=?,blur_class=?,year=?,month=?,analyzed_size=?,analyzed_mtime=? WHERE path=?',
      (date,w,h,ph,score,'review' if score<60 else 'ok',d.year,d.month,st.st_size,st.st_mtime,str(p)))
    c.commit();tick(p)
   except Exception:tick(p,True)

def sha(path):
 h=hashlib.sha256()
 with open(path,'rb') as f:
  for chunk in iter(lambda:f.read(1024*1024),b''):h.update(chunk)
 return h.hexdigest()

def hash_worker():
 with db() as c:
  rows=c.execute('SELECT * FROM media WHERE size IN (SELECT size FROM media GROUP BY size HAVING COUNT(*)>1)').fetchall()
  with lock:state['total']=len(rows)
  for r in rows:
   if stop.is_set():return
   try:
    p=Path(r['path']);st=p.stat()
    if r['sha256'] and st.st_size==r['size'] and st.st_mtime==r['mtime']:tick(p);continue
    c.execute('UPDATE media SET sha256=? WHERE path=?',(sha(p),str(p)));c.commit();tick(p)
   except Exception:tick(r['path'],True)

@app.post('/api/scan')
def scan(req:Paths):
 if not 1<=len(req.paths)<=20:raise HTTPException(400,'Provide 1-20 folders')
 roots=[]
 for raw in req.paths:
  p=Path(raw)
  if not p.is_dir():raise HTTPException(400,f'Folder not found: {raw}')
  roots.append(str(p.resolve()))
 return launch('scan',scan_worker,roots)
@app.post('/api/analyze')
def analyze():return launch('exif-phash-blur',analyze_worker)
@app.post('/api/hash')
def hashes():return launch('sha256',hash_worker)
@app.post('/api/stop')
def stop_job():stop.set();return {'ok':True}
@app.get('/api/status')
def status():
 with lock:return dict(state)
@app.get('/api/stats')
def stats():
 with db() as c:
  totals=[dict(r) for r in c.execute('SELECT kind,COUNT(*) count,SUM(size) bytes FROM media GROUP BY kind')]
  blur=c.execute('SELECT COUNT(*) FROM media WHERE blur IS NOT NULL AND blur<60').fetchone()[0]
 return {'totals':totals,'files':sum(x['count'] for x in totals),'blurry_candidates':blur}
@app.get('/api/media')
def media(page:int=1,kind:str='',limit:int=40):
 if page<1 or limit<1 or limit>100 or kind not in ('','photo','video'):raise HTTPException(400)
 where=' WHERE kind=?' if kind else '';params=[kind] if kind else []
 with db() as c:
  total=c.execute('SELECT COUNT(*) FROM media'+where,params).fetchone()[0]
  items=[dict(r) for r in c.execute('SELECT path,kind,size,year,month,captured,width,height,blur FROM media'+where+' ORDER BY year DESC,month DESC,path LIMIT ? OFFSET ?',params+[limit,(page-1)*limit])]
 return {'total':total,'items':items}
@app.get('/api/duplicates')
def duplicates():
 with db() as c:
  groups=[]
  for r in c.execute('SELECT sha256,COUNT(*) n,MAX(size) size FROM media WHERE sha256 IS NOT NULL GROUP BY sha256 HAVING COUNT(*)>1 ORDER BY (COUNT(*)-1)*MAX(size) DESC LIMIT 100'):
   paths=[x[0] for x in c.execute('SELECT path FROM media WHERE sha256=? ORDER BY path',(r['sha256'],))]
   groups.append({'paths':paths,'saving':(r['n']-1)*r['size']})
 return {'groups':groups}
@app.get('/api/similar')
def similar():
 with db() as c:rows=[dict(r) for r in c.execute('SELECT path,phash,width,height FROM media WHERE phash IS NOT NULL LIMIT 10000')]
 buckets={}
 for i,r in enumerate(rows):
  for k in range(4):buckets.setdefault((k,r['phash'][k*4:k*4+4]),[]).append(i)
 pairs=set()
 for ids in buckets.values():
  if len(ids)>400:continue
  for j,i in enumerate(ids):
   for z in ids[j+1:]:pairs.add((min(i,z),max(i,z)))
 result=[]
 for i,j in sorted(pairs):
  d=(int(rows[i]['phash'],16)^int(rows[j]['phash'],16)).bit_count()
  if 0<d<=6:result.append({'a':rows[i],'b':rows[j],'distance':d})
  if len(result)>=60:break
 return {'pairs':result}
@app.get('/api/thumbnail')
def thumb(path:str):
 with db() as c:r=c.execute('SELECT kind FROM media WHERE path=?',(path,)).fetchone()
 if not r or r['kind']!='photo':raise HTTPException(404)
 p=Path(path)
 if not p.is_file():raise HTTPException(404)
 folder=DATA/'thumbs';folder.mkdir(exist_ok=True)
 st=p.stat();dest=folder/(hashlib.sha256(f'{path}|{st.st_mtime}|{st.st_size}'.encode()).hexdigest()+'.jpg')
 if not dest.exists():
  try:
   with Image.open(p) as im:
    im=ImageOps.exif_transpose(im);im.thumbnail((320,320));im.convert('RGB').save(dest,'JPEG',quality=80)
  except Exception:raise HTTPException(415,'Unsupported image')
 return FileResponse(dest,media_type='image/jpeg')

# Plans are dry-run snapshots. All output file names include stable path fingerprints.
def make_plan(action,dest,threshold):
 if action not in ('organize','duplicates','similar','blur_quarantine'):raise HTTPException(400,'Unknown action')
 if not 1<=threshold<=1000:raise HTTPException(400,'Blur threshold must be 1-1000')
 base=Path(dest).expanduser().resolve()
 if base==Path(base.anchor):raise HTTPException(400,'Destination must be a subfolder')
 with db() as c:
  if action=='organize':sources=[(r['path'],f"{r['year']:04d}/{r['month']:02d}/"+('Photos' if r['kind']=='photo' else 'Videos')) for r in c.execute('SELECT path,kind,year,month FROM media')]
  elif action=='duplicates':
   sources=[]
   for row in c.execute('SELECT sha256 FROM media WHERE sha256 IS NOT NULL GROUP BY sha256 HAVING COUNT(*)>1'):
    paths=[x[0] for x in c.execute('SELECT path FROM media WHERE sha256=? ORDER BY path',(row[0],))]
    sources.extend((p,'Review_Duplicates') for p in paths[1:])
  elif action=='similar':
   candidates=set()
   for pair in similar()['pairs']:
    a,b=pair['a'],pair['b'];ap=(a['width'] or 0)*(a['height'] or 0);bp=(b['width'] or 0)*(b['height'] or 0)
    if ap and bp and ap!=bp:candidates.add(a['path'] if ap<bp else b['path'])
   sources=[(p,'Review_Similar') for p in candidates]
  else:
   # Do not move all low-texture photos automatically: restrict to severely low scores.
   sources=[(r['path'],'Ready_For_Deletion/Blurry') for r in c.execute('SELECT path FROM media WHERE kind="photo" AND blur IS NOT NULL AND blur<?',(threshold,))]
 result=[]
 for path,sub in sources:
  src=Path(path)
  if not src.is_file():continue
  if src.resolve().is_relative_to(base):continue
  fingerprint=hashlib.sha256(str(src).encode()).hexdigest()[:12]
  target=base/sub/(fingerprint+'_'+src.name)
  result.append({'source':str(src),'target':str(target),'bytes':src.stat().st_size})
 return result

@app.post('/api/plan')
def plan(req:PlanReq):
 with lock:
  if state['running']:raise HTTPException(409,'Wait for analysis to finish')
 manifest=make_plan(req.action,req.destination,req.blur_threshold)
 token=str(uuid.uuid4());plans[token]={'action':req.action,'manifest':manifest,'created':time.time()}
 return {'plan_id':token,'count':len(manifest),'bytes':sum(x['bytes'] for x in manifest),'samples':manifest[:40],
         'mode':'MOVE ORIGINALS to quarantine' if req.action=='blur_quarantine' else 'COPY ONLY; originals remain'}

def copy_verified(src,dst):
 dst.parent.mkdir(parents=True,exist_ok=True)
 if dst.exists():raise FileExistsError(str(dst))
 tmp=dst.with_name(dst.name+'.partial-'+uuid.uuid4().hex)
 try:
  shutil.copy2(src,tmp)
  if sha(src)!=sha(tmp):raise IOError('SHA-256 verification failed')
  os.replace(tmp,dst)
 finally:
  if tmp.exists():tmp.unlink()

def execute_worker(opid,action,items):
 with db() as c:
  entries=[]
  for item in items:
   if stop.is_set():break
   src=Path(item['source']);dst=Path(item['target'])
   try:
    if not src.is_file() or src.stat().st_size!=item['bytes']:raise IOError('Source missing or changed')
    # For B: verified copy then remove original only after verification.
    copy_verified(src,dst)
    if action=='blur_quarantine':
     try:src.unlink()
     except Exception:
      # Both copies exist; record failure, do not attempt another destructive operation.
      raise IOError('Copy verified but original could not be removed; review both paths')
    entries.append({'source':str(src),'target':str(dst),'status':'moved' if action=='blur_quarantine' else 'copied'})
    tick(src)
   except Exception as e:
    entries.append({'source':str(src),'target':str(dst),'status':'error','message':str(e)});tick(src,True)
   c.execute('UPDATE operations SET manifest=? WHERE id=?',(json.dumps(entries),opid));c.commit()
  c.execute('UPDATE operations SET status=? WHERE id=?',('stopped' if stop.is_set() else 'completed',opid))

@app.post('/api/execute')
def execute(req:ExecuteReq):
 p=plans.get(req.plan_id)
 if not p or time.time()-p['created']>3600:raise HTTPException(404,'Plan expired')
 if not req.confirm_backup:raise HTTPException(400,'Independent backup confirmation required')
 if p['action']=='blur_quarantine' and not req.confirm_move:raise HTTPException(400,'Explicit original-file move confirmation required')
 if not p['manifest']:raise HTTPException(400,'No files to process')
 begin('quarantine-move' if p['action']=='blur_quarantine' else 'verified-copy')
 opid=str(uuid.uuid4())
 with db() as c:c.execute('INSERT INTO operations VALUES (?,?,?,?,?)',(opid,datetime.now().isoformat(),p['action'],'running','[]'))
 with lock:state['total']=len(p['manifest'])
 threading.Thread(target=run_job,args=(execute_worker,(opid,p['action'],p['manifest'])),daemon=True).start()
 del plans[req.plan_id]
 return {'operation_id':opid}

@app.get('/api/operations')
def operations():
 with db() as c:rows=[dict(r) for r in c.execute('SELECT * FROM operations ORDER BY created DESC LIMIT 30')]
 return {'operations':[{'id':r['id'],'action':r['action'],'created':r['created'],'status':r['status'],'items':len(json.loads(r['manifest']))} for r in rows]}

@app.post('/api/undo')
def undo(req:UndoReq):
 with lock:
  if state['running']:raise HTTPException(409,'Job running')
 with db() as c:
  r=c.execute('SELECT * FROM operations WHERE id=?',(req.operation_id,)).fetchone()
  if not r:raise HTTPException(404)
  restored=skipped=0
  for e in json.loads(r['manifest']):
   src=Path(e['source']);dst=Path(e['target'])
   try:
    if e['status']=='moved' and dst.is_file() and not src.exists():
     src.parent.mkdir(parents=True,exist_ok=True)
     copy_verified(dst,src)
     if sha(src)==sha(dst):dst.unlink();restored+=1
    elif e['status']=='copied' and dst.is_file():
     review=dst.parent/'Undo_Review'/dst.name;review.parent.mkdir(exist_ok=True)
     if not review.exists():dst.rename(review);restored+=1
     else:skipped+=1
    else:skipped+=1
   except Exception:skipped+=1
  c.execute('UPDATE operations SET status=? WHERE id=?',(f'undo restored {restored}; skipped {skipped}',req.operation_id))
 return {'restored':restored,'skipped':skipped}

@app.get('/')
def home():
 p=DIST/'index.html'
 if not p.is_file():raise HTTPException(503,'Build frontend with npm run build')
 return FileResponse(p,media_type='text/html')
@app.get('/assets/{name}')
def asset(name:str):
 p=DIST/'assets'/name
 if not p.is_file():raise HTTPException(404)
 return FileResponse(p,media_type={'.js':'text/javascript','.css':'text/css'}.get(p.suffix,'application/octet-stream'))

class RepairReq(BaseModel):destination:str;threshold:float=60

def repair_worker(destination,threshold):
 with db() as c:
  rows=c.execute('SELECT path FROM media WHERE kind="photo" AND blur IS NOT NULL AND blur<?',(threshold,)).fetchall()
  with lock:state['total']=len(rows)
  for r in rows:
   if stop.is_set():return
   p=Path(r['path'])
   try:
    fingerprint=hashlib.sha256(str(p).encode()).hexdigest()[:12]
    out=destination/'Repaired'/'Enhanced'/(fingerprint+'_'+p.stem+'.jpg')
    if out.exists():tick(p);continue
    out.parent.mkdir(parents=True,exist_ok=True)
    with Image.open(p) as im:
     enhanced=ImageOps.exif_transpose(im).convert('RGB').filter(ImageFilter.UnsharpMask(radius=2,percent=135,threshold=3))
     enhanced.save(out,'JPEG',quality=94)
    tick(p)
   except Exception:tick(p,True)

@app.post('/api/repair')
def repair(req:RepairReq):
 if not 1<=req.threshold<=1000:raise HTTPException(400,'Invalid threshold')
 dest=Path(req.destination).expanduser().resolve()
 if dest==Path(dest.anchor):raise HTTPException(400,'Choose a destination subfolder')
 return launch('repair-preview',repair_worker,dest,req.threshold)

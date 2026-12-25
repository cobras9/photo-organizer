"""Optional independent tools retained from milestones 1-6."""
import os,hashlib,sqlite3,threading,uuid,json,time
from pathlib import Path
from datetime import datetime
from fastapi import HTTPException
from pydantic import BaseModel
from PIL import Image,ImageOps,ImageFilter
from . import main as core
app=core.app
with core.db() as c:
 c.execute('CREATE TABLE IF NOT EXISTS feature_hashes(path TEXT PRIMARY KEY,sha256 TEXT,size INTEGER,mtime REAL)')
 c.execute('CREATE TABLE IF NOT EXISTS feature_blur(path TEXT PRIMARY KEY,score REAL,size INTEGER,mtime REAL)')
class OrganizeRequest(BaseModel):destination:str;overwrite:bool=False
class BlurRequest(BaseModel):destination:str;threshold:float=40
class FeatureExecute(BaseModel):plan_id:str;confirm_backup:bool=False;confirm_overwrite:bool=False

def sha(p):
 h=hashlib.sha256()
 with open(p,'rb') as f:
  for chunk in iter(lambda:f.read(1024*1024),b''):h.update(chunk)
 return h.hexdigest()

def worker_hash():
 with core.db() as c:
  rows=c.execute('SELECT path,size,mtime FROM media WHERE size IN (SELECT size FROM media GROUP BY size HAVING COUNT(*)>1)').fetchall()
  for r in rows:
   if core.stop.is_set():break
   try:
    p=Path(r['path']);st=p.stat()
    old=c.execute('SELECT * FROM feature_hashes WHERE path=?',(str(p),)).fetchone()
    if not old or old['size']!=st.st_size or old['mtime']!=st.st_mtime:
     c.execute('INSERT OR REPLACE INTO feature_hashes VALUES(?,?,?,?)',(str(p),sha(p),st.st_size,st.st_mtime));c.commit()
    core.tick()
   except Exception:core.tick(True)
@app.post('/api/features/hash')
def hash_duplicates():return core.start('SHA256 duplicates',worker_hash)
@app.get('/api/features/duplicates')
def duplicates():
 with core.db() as c:
  groups=[]
  for r in c.execute('SELECT sha256,COUNT(*) n,MAX(size) size FROM feature_hashes GROUP BY sha256 HAVING COUNT(*)>1 ORDER BY (COUNT(*)-1)*MAX(size) DESC LIMIT 100'):
   paths=[x[0] for x in c.execute('SELECT path FROM feature_hashes WHERE sha256=?',(r['sha256'],))]
   groups.append({'paths':paths,'saving':(r['n']-1)*r['size']})
 return {'groups':groups}

def blur_score(im):
 import numpy as np
 g=ImageOps.grayscale(im);g.thumbnail((800,800));a=np.asarray(g,dtype=np.float32)
 if min(a.shape)<3:return 0.0
 lap=-4*a[1:-1,1:-1]+a[:-2,1:-1]+a[2:,1:-1]+a[1:-1,:-2]+a[1:-1,2:]
 return float(lap.var())
def worker_blur():
 with core.db() as c:
  for r in c.execute("SELECT path FROM media WHERE kind='photo'").fetchall():
   if core.stop.is_set():break
   try:
    p=Path(r['path']);st=p.stat()
    with Image.open(p) as im:score=blur_score(ImageOps.exif_transpose(im))
    c.execute('INSERT OR REPLACE INTO feature_blur VALUES(?,?,?,?)',(str(p),score,st.st_size,st.st_mtime));c.commit();core.tick()
   except Exception:core.tick(True)
@app.post('/api/features/blur')
def analyze_blur():return core.start('blur analysis',worker_blur)
@app.get('/api/features/blur')
def blur_results(limit:int=100):
 with core.db() as c:return {'items':[dict(r) for r in c.execute('SELECT * FROM feature_blur ORDER BY score LIMIT ?',(min(max(limit,1),200),))]}

def worker_repair(dest,threshold):
 with core.db() as c:
  rows=c.execute('SELECT path FROM feature_blur WHERE score<?',(threshold,)).fetchall()
 for r in rows:
  if core.stop.is_set():break
  p=Path(r['path']);out=dest/'Repaired'/(hashlib.sha256(str(p).encode()).hexdigest()[:12]+'_'+p.stem+'.jpg')
  try:
   if out.exists():core.tick();continue
   out.parent.mkdir(parents=True,exist_ok=True)
   with Image.open(p) as im:ImageOps.exif_transpose(im).convert('RGB').filter(ImageFilter.UnsharpMask(radius=2,percent=135,threshold=3)).save(out,'JPEG',quality=94)
   core.tick()
  except Exception:core.tick(True)
@app.post('/api/features/repair')
def repair(req:BlurRequest):
 if not 1<=req.threshold<=1000:raise HTTPException(400)
 return core.start('repair copies',worker_repair,Path(req.destination).resolve(),req.threshold)

def feature_plan(action,dest,overwrite=False,threshold=40):
 if dest==Path(dest.anchor):raise HTTPException(400,'Choose a subfolder')
 with core.db() as c:
  if action=='organize':
   rows=c.execute("SELECT path,kind,year FROM media WHERE kind IN ('photo','video')").fetchall()
   sources=[(r['path'],dest/('Photos' if r['kind']=='photo' else 'Videos')/(str(r['year']) if r['year'] else 'Unknown_Date')/Path(r['path']).name) for r in rows]
  elif action=='duplicate_review':
   sources=[]
   for r in c.execute('SELECT sha256 FROM feature_hashes GROUP BY sha256 HAVING COUNT(*)>1'):
    paths=[x[0] for x in c.execute('SELECT path FROM feature_hashes WHERE sha256=? ORDER BY path',(r[0],))]
    sources.extend((p,dest/'Review_Duplicates'/(hashlib.sha256(p.encode()).hexdigest()[:12]+'_'+Path(p).name)) for p in paths[1:])
  elif action=='blur_review':
   sources=[(r['path'],dest/'Ready_For_Deletion'/'Blurry'/(hashlib.sha256(r['path'].encode()).hexdigest()[:12]+'_'+Path(r['path']).name)) for r in c.execute('SELECT path FROM feature_blur WHERE score<?',(threshold,))]
  else:raise HTTPException(400)
 entries=[];skipped=0
 for raw,target in sources:
  p=Path(raw)
  if not p.is_file() or p.resolve().is_relative_to(dest) or not core.same_volume(p,target):skipped+=1;continue
  if target.exists() and not overwrite:skipped+=1;continue
  st=p.stat();entries.append({'source':str(p),'target':str(target),'size':st.st_size,'mtime':st.st_mtime,'overwrite':target.exists()})
 return entries,skipped
@app.post('/api/features/plan/{action}')
def plan(action:str,req:OrganizeRequest):
 if core.job['running']:raise HTTPException(409)
 entries,skipped=feature_plan(action,Path(req.destination).resolve(),req.overwrite)
 token=str(uuid.uuid4());core.plans[token]={'items':entries,'created':time.time(),'action':action}
 return {'plan_id':token,'count':len(entries),'skipped':skipped,'overwrite_count':sum(x['overwrite'] for x in entries),'samples':entries[:50]}
@app.post('/api/features/execute')
def execute(req:FeatureExecute):
 p=core.plans.get(req.plan_id)
 if not p or time.time()-p['created']>3600:raise HTTPException(404)
 if not req.confirm_backup:raise HTTPException(400,'Backup required')
 if any(x['overwrite'] for x in p['items']) and not req.confirm_overwrite:raise HTTPException(400,'Confirm destructive overwrite')
 if not p['items']:raise HTTPException(400,'Nothing to move')
 opid=str(uuid.uuid4())
 with core.db() as c:c.execute('INSERT INTO operations VALUES(?,?,?,?)',(opid,datetime.now().isoformat(),'running','[]'))
 def move():
  log=[]
  with core.db() as c:
   for e in p['items']:
    if core.stop.is_set():break
    src=Path(e['source']);dst=Path(e['target'])
    try:
     st=src.stat()
     if st.st_size!=e['size'] or st.st_mtime!=e['mtime'] or not core.same_volume(src,dst):raise IOError('Source changed or cross-drive')
     dst.parent.mkdir(parents=True,exist_ok=True)
     if dst.exists() and not e['overwrite']:raise FileExistsError(str(dst))
     os.replace(src,dst)
     c.execute('DELETE FROM media WHERE path=?',(str(dst),))
     c.execute('UPDATE media SET path=? WHERE path=?',(str(dst),str(src)))
     log.append({**e,'status':'moved'});core.tick()
    except Exception as ex:log.append({**e,'status':'error','message':str(ex)});core.tick(True)
    c.execute('UPDATE operations SET manifest=? WHERE id=?',(json.dumps(log),opid));c.commit()
   c.execute('UPDATE operations SET status=? WHERE id=?',('stopped' if core.stop.is_set() else 'completed',opid))
 core.start('optional move',move);del core.plans[req.plan_id]
 return {'operation_id':opid}

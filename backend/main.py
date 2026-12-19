"""Photo Organizer: local-first, non-destructive media catalog and review workflow."""
import hashlib
import json
import os
import shutil
import sqlite3
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel
from PIL import Image, ImageOps
import imagehash

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / 'data' / 'media.db'
DIST = ROOT / 'frontend' / 'dist'
DB.parent.mkdir(exist_ok=True)
PHOTOS = {'.jpg','.jpeg','.png','.heic','.heif','.webp','.gif','.tif','.tiff','.bmp','.dng','.cr2','.nef','.arw'}
VIDEOS = {'.mp4','.mov','.avi','.mkv','.wmv','.m4v','.mts','.3gp','.mpg','.mpeg'}
app = FastAPI(title='Photo Organizer')
mutex = threading.RLock()
stop = threading.Event()
job = {'running':False,'kind':'idle','processed':0,'total':0,'errors':0,'current':'','stop_requested':False}

def db():
    c=sqlite3.connect(DB,timeout=30)
    c.row_factory=sqlite3.Row
    c.execute('PRAGMA busy_timeout=30000')
    return c

with db() as c:
    # Upgrade existing Milestone 1/2 databases without discarding indexed paths.
    old_cols={r['name'] for r in c.execute('PRAGMA table_info(media)')}
    if old_cols and 'mtime' not in old_cols:
        c.execute('ALTER TABLE media RENAME TO media_legacy')
    c.executescript('''
    CREATE TABLE IF NOT EXISTS media(path TEXT PRIMARY KEY, kind TEXT, size INTEGER, mtime REAL, year INTEGER, month INTEGER, captured TEXT, width INTEGER, height INTEGER, phash TEXT, sha256 TEXT, analyzed_mtime REAL, analyzed_size INTEGER, scanned_at REAL);
    CREATE INDEX IF NOT EXISTS ix_size ON media(size);
    CREATE INDEX IF NOT EXISTS ix_date ON media(year,month);
    CREATE INDEX IF NOT EXISTS ix_hash ON media(sha256);
    CREATE TABLE IF NOT EXISTS operations(id TEXT PRIMARY KEY, created TEXT, action TEXT, status TEXT, manifest TEXT);
    ''')
    if old_cols and 'mtime' not in old_cols:
        legacy_cols={r['name'] for r in c.execute('PRAGMA table_info(media_legacy)')}
        modified='modified' if 'modified' in legacy_cols else 'mtime'
        c.execute(f'INSERT OR IGNORE INTO media(path,kind,size,mtime,year,month) SELECT path,kind,size,{modified},year,month FROM media_legacy')
        c.execute('DROP TABLE media_legacy')


class Paths(BaseModel): paths:list[str]
class PlanRequest(BaseModel):
    action:str  # organize | quarantine_duplicates
    destination:str
class ExecuteRequest(BaseModel):
    plan_id:str
    confirm_backup:bool=False
class UndoRequest(BaseModel): operation_id:str

plans={}

def begin(kind):
    with mutex:
        if job['running']: raise HTTPException(409,'Another job is running')
        job.update(running=True,kind=kind,processed=0,total=0,errors=0,current='',stop_requested=False)
        stop.clear()

def finish():
    with mutex: job.update(running=False,kind='idle',current='')

def tick(path=None,error=False):
    with mutex:
        job['processed']+=1
        if path:job['current']=str(path)
        if error:job['errors']+=1

def scan_worker(roots):
    try:
        with db() as c:
            batch=[]
            for root in roots:
                if stop.is_set():break
                for folder,dirs,files in os.walk(root, onerror=lambda _:tick(error=True)):
                    if stop.is_set():break
                    dirs[:]=[d for d in dirs if not d.startswith('$')]
                    for name in files:
                        if stop.is_set():break
                        p=Path(folder)/name
                        ext=p.suffix.lower()
                        if ext not in PHOTOS|VIDEOS:continue
                        try:
                            s=p.stat()
                            dt=datetime.fromtimestamp(s.st_mtime)
                            batch.append((str(p),'photo' if ext in PHOTOS else 'video',s.st_size,s.st_mtime,dt.year,dt.month,time.time()))
                            if len(batch)>=250:
                                c.executemany('''INSERT INTO media(path,kind,size,mtime,year,month,scanned_at) VALUES (?,?,?,?,?,?,?)
                                ON CONFLICT(path) DO UPDATE SET kind=excluded.kind,size=excluded.size,mtime=excluded.mtime,year=excluded.year,month=excluded.month,scanned_at=excluded.scanned_at,
                                captured=CASE WHEN media.mtime=excluded.mtime AND media.size=excluded.size THEN media.captured ELSE NULL END,
                                phash=CASE WHEN media.mtime=excluded.mtime AND media.size=excluded.size THEN media.phash ELSE NULL END,
                                sha256=CASE WHEN media.mtime=excluded.mtime AND media.size=excluded.size THEN media.sha256 ELSE NULL END''',batch)
                                c.commit();batch.clear()
                            tick(p)
                        except (OSError,ValueError,OverflowError):tick(p,True)
            if batch:
                c.executemany('''INSERT INTO media(path,kind,size,mtime,year,month,scanned_at) VALUES (?,?,?,?,?,?,?)
                ON CONFLICT(path) DO UPDATE SET kind=excluded.kind,size=excluded.size,mtime=excluded.mtime,year=excluded.year,month=excluded.month,scanned_at=excluded.scanned_at,
                captured=CASE WHEN media.mtime=excluded.mtime AND media.size=excluded.size THEN media.captured ELSE NULL END,
                phash=CASE WHEN media.mtime=excluded.mtime AND media.size=excluded.size THEN media.phash ELSE NULL END,
                sha256=CASE WHEN media.mtime=excluded.mtime AND media.size=excluded.size THEN media.sha256 ELSE NULL END''',batch)
                c.commit()
    finally:finish()

def exif_capture(img):
    try:
        ex=img.getexif()
        for tag in (36867,36868,306):
            val=ex.get(tag)
            if val:
                try:return datetime.strptime(str(val)[:19],'%Y:%m:%d %H:%M:%S').isoformat(timespec='seconds')
                except ValueError:pass
    except Exception:pass
    return None

def analyze_worker():
    try:
        with db() as c:
            rows=c.execute("SELECT * FROM media WHERE kind='photo'").fetchall()
            with mutex:job['total']=len(rows)
            for r in rows:
                if stop.is_set():break
                try:
                    p=Path(r['path']);s=p.stat()
                    if r['phash'] and r['analyzed_size']==s.st_size and r['analyzed_mtime']==s.st_mtime:
                        tick(p);continue
                    with Image.open(p) as im:
                        captured=exif_capture(im)
                        w,h=im.size
                        im=ImageOps.exif_transpose(im)
                        im.thumbnail((512,512))
                        ph=str(imagehash.phash(im.convert('RGB')))
                    dt=datetime.fromisoformat(captured) if captured else datetime.fromtimestamp(s.st_mtime)
                    c.execute('UPDATE media SET captured=?,width=?,height=?,phash=?,year=?,month=?,analyzed_size=?,analyzed_mtime=? WHERE path=?',
                              (captured,w,h,ph,dt.year,dt.month,s.st_size,s.st_mtime,str(p)))
                    c.commit();tick(p)
                except Exception:tick(r['path'],True)
    finally:finish()

def digest(path):
    h=hashlib.sha256()
    with open(path,'rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
    return h.hexdigest()

def hash_worker():
    try:
        with db() as c:
            rows=c.execute('SELECT * FROM media WHERE size IN (SELECT size FROM media GROUP BY size HAVING COUNT(*)>1)').fetchall()
            with mutex:job['total']=len(rows)
            for r in rows:
                if stop.is_set():break
                try:
                    p=Path(r['path']);s=p.stat()
                    if r['sha256'] and r['size']==s.st_size and r['mtime']==s.st_mtime:
                        tick(p);continue
                    h=digest(p)
                    c.execute('UPDATE media SET sha256=?,size=?,mtime=? WHERE path=?',(h,s.st_size,s.st_mtime,str(p)))
                    c.commit();tick(p)
                except Exception:tick(r['path'],True)
    finally:finish()

def launch(kind,fn,*args):
    begin(kind)
    threading.Thread(target=fn,args=args,daemon=True).start()
    return {'ok':True}

@app.post('/api/scan')
def scan(req:Paths):
    if not 1<=len(req.paths)<=20:raise HTTPException(400,'Select 1 to 20 folders')
    roots=[]
    for raw in req.paths:
        p=Path(raw).expanduser()
        if not p.is_dir():raise HTTPException(400,f'Folder missing: {raw}')
        roots.append(str(p.resolve()))
    return launch('scan',scan_worker,roots)

@app.post('/api/analyze')
def analyze():return launch('metadata',analyze_worker)
@app.post('/api/hash')
def hash_duplicates():return launch('hash',hash_worker)
@app.post('/api/stop')
def stop_job():
    stop.set()
    with mutex:job['stop_requested']=True
    return {'ok':True}
@app.get('/api/status')
def status():
    with mutex:return dict(job)

@app.get('/api/stats')
def stats():
    with db() as c:
        counts=[dict(x) for x in c.execute('SELECT kind,COUNT(*) count,SUM(size) bytes FROM media GROUP BY kind')]
        years=[dict(x) for x in c.execute('SELECT year,kind,COUNT(*) count FROM media GROUP BY year,kind ORDER BY year DESC LIMIT 80')]
        exif=c.execute('SELECT COUNT(*) FROM media WHERE captured IS NOT NULL').fetchone()[0]
    return {'totals':counts,'years':years,'files':sum(x['count'] for x in counts),'exif':exif}

@app.get('/api/media')
def media(page:int=1,kind:str='',year:int|None=None,limit:int=40):
    if page<1 or limit<1 or limit>100 or kind not in ('','photo','video'):raise HTTPException(400)
    where=[];args=[]
    if kind:where.append('kind=?');args.append(kind)
    if year is not None:where.append('year=?');args.append(year)
    clause=(' WHERE '+' AND '.join(where)) if where else ''
    with db() as c:
        count=c.execute('SELECT COUNT(*) FROM media'+clause,args).fetchone()[0]
        items=[dict(x) for x in c.execute('SELECT path,kind,size,year,month,captured,width,height FROM media'+clause+' ORDER BY year DESC,month DESC,path LIMIT ? OFFSET ?',args+[limit,(page-1)*limit])]
    return {'total':count,'items':items}

@app.get('/api/duplicates')
def duplicates(limit:int=100):
    if not 1<=limit<=200:raise HTTPException(400)
    with db() as c:
        groups=[]
        for r in c.execute('SELECT sha256,COUNT(*) n,MAX(size) size FROM media WHERE sha256 IS NOT NULL GROUP BY sha256 HAVING COUNT(*)>1 ORDER BY (COUNT(*)-1)*MAX(size) DESC LIMIT ?',(limit,)):
            paths=[x[0] for x in c.execute('SELECT path FROM media WHERE sha256=? ORDER BY path',(r['sha256'],))]
            groups.append({'hash':r['sha256'],'paths':paths,'count':r['n'],'saving':(r['n']-1)*r['size']})
    return {'groups':groups}

@app.get('/api/similar')
def similar(distance:int=6,limit:int=80):
    if not 1<=distance<=16 or not 1<=limit<=200:raise HTTPException(400)
    with db() as c:rows=[dict(r) for r in c.execute('SELECT path,phash,width,height FROM media WHERE phash IS NOT NULL')]
    # Multi-index prefix blocks improve recall over a single prefix, with a candidate cap.
    buckets={}
    for i,r in enumerate(rows):
        for k in range(4):buckets.setdefault((k,r['phash'][k*4:(k+1)*4]),[]).append(i)
    candidates=set()
    for ids in buckets.values():
        if len(ids)>1000:continue
        for i,x in enumerate(ids):
            for y in ids[i+1:]:candidates.add((min(x,y),max(x,y)))
    pairs=[]
    for i,j in sorted(candidates):
        a,b=rows[i],rows[j]
        d=(int(a['phash'],16)^int(b['phash'],16)).bit_count()
        if 0<d<=distance:pairs.append({'a':a,'b':b,'distance':d})
        if len(pairs)>=limit:break
    return {'pairs':pairs,'note':'Heuristic candidates; not guaranteed complete. Never auto-delete.'}

@app.get('/api/thumbnail')
def thumbnail(path:str):
    # Only serve previously indexed photo paths; never accept arbitrary file paths.
    with db() as c:r=c.execute('SELECT kind FROM media WHERE path=?',(path,)).fetchone()
    if not r or r['kind']!='photo':raise HTTPException(404)
    p=Path(path)
    if not p.is_file():raise HTTPException(404)
    cache=ROOT/'data'/'thumbs';cache.mkdir(exist_ok=True)
    st=p.stat();key=hashlib.sha256(f'{path}|{st.st_size}|{st.st_mtime}'.encode()).hexdigest()
    target=cache/(key+'.jpg')
    if not target.exists():
        try:
            with Image.open(p) as im:
                im=ImageOps.exif_transpose(im)
                im.thumbnail((360,360))
                im.convert('RGB').save(target,'JPEG',quality=80)
        except Exception:raise HTTPException(415,'Unsupported photo format')
    return FileResponse(target,media_type='image/jpeg')

# Preview creates a server-side plan, but does not touch media.
def build_plan(action,dest):
    if action not in ('organize','quarantine_duplicates','quarantine_similar'):raise HTTPException(400,'Invalid action')
    destination=Path(dest).expanduser().resolve()
    if destination == Path(destination.anchor):raise HTTPException(400,'Destination must be a subfolder, not drive root')
    with db() as c:
        if action=='organize':
            rows=c.execute('SELECT path,kind,year,month,size FROM media ORDER BY path').fetchall()
            sources=[(r['path'],f"{r['year']:04d}/{r['month']:02d}/"+('Photos' if r['kind']=='photo' else 'Videos')) for r in rows]
        elif action=='quarantine_duplicates':
            sources=[]
            for group in c.execute('SELECT sha256 FROM media WHERE sha256 IS NOT NULL GROUP BY sha256 HAVING COUNT(*)>1'):
                paths=[r[0] for r in c.execute('SELECT path FROM media WHERE sha256=? ORDER BY path',(group[0],))]
                for p in paths[1:]:sources.append((p,'Review_Duplicates'))
        else:
            # Conservative heuristic: suggest the lower-resolution member of each close pHash pair.
            pairs=similar(distance=4,limit=200)['pairs']
            candidates=set()
            for pair in pairs:
                a,b=pair['a'],pair['b']
                ap=(a['width'] or 0)*(a['height'] or 0)
                bp=(b['width'] or 0)*(b['height'] or 0)
                if ap and bp and ap!=bp:
                    candidates.add(a['path'] if ap<bp else b['path'])
            sources=[(p,'Review_Similar') for p in sorted(candidates)]
    manifest=[];seen=set()
    for src,sub in sources:
        source=Path(src)
        if not source.is_file():continue
        try:
            if source.resolve().is_relative_to(destination):continue
        except (OSError,ValueError):continue
        name=source.name
        # Preserve unique identity even for same-named files.
        prefix=hashlib.sha256(str(source).encode()).hexdigest()[:12]
        target=destination/sub/(prefix+'_'+name)
        if str(target).lower() in seen:continue
        seen.add(str(target).lower())
        manifest.append({'source':str(source),'target':str(target),'bytes':source.stat().st_size})
    return manifest

@app.post('/api/plan')
def preview(req:PlanRequest):
    with mutex:
        if job['running']:raise HTTPException(409,'Wait for job to finish')
    manifest=build_plan(req.action,req.destination)
    token=str(uuid.uuid4())
    plans[token]={'action':req.action,'manifest':manifest,'created':time.time()}
    return {'plan_id':token,'action':req.action,'count':len(manifest),'bytes':sum(x['bytes'] for x in manifest),'samples':manifest[:30],
            'mode':'COPY ONLY: originals remain untouched; review candidates are copied, not deleted.'}

def copy_verified(source,target):
    target.parent.mkdir(parents=True,exist_ok=True)
    if target.exists():raise FileExistsError(str(target))
    tmp=target.with_name(target.name+'.partial-'+uuid.uuid4().hex)
    try:
        shutil.copy2(source,tmp)
        if tmp.stat().st_size!=source.stat().st_size or digest(tmp)!=digest(source):raise IOError('Copy verification failed')
        os.replace(tmp,target)
    finally:
        if tmp.exists():tmp.unlink()

def execute_worker(opid,action,manifest):
    entries=[]
    try:
        with db() as c:
            for item in manifest:
                if stop.is_set():break
                src=Path(item['source']);dst=Path(item['target'])
                try:
                    if not src.is_file() or src.stat().st_size!=item['bytes']:raise IOError('Source changed')
                    copy_verified(src,dst)
                    entries.append({'source':str(src),'target':str(dst),'status':'copied'})
                    tick(src)
                except Exception as e:
                    entries.append({'source':str(src),'target':str(dst),'status':'error','message':str(e)})
                    tick(src,True)
                c.execute('UPDATE operations SET manifest=? WHERE id=?',(json.dumps(entries),opid));c.commit()
            c.execute('UPDATE operations SET status=? WHERE id=?',('stopped' if stop.is_set() else 'completed',opid));c.commit()
    finally:finish()

@app.post('/api/execute')
def execute(req:ExecuteRequest):
    if not req.confirm_backup:raise HTTPException(400,'Confirm independent backup before copying')
    plan=plans.get(req.plan_id)
    if not plan or time.time()-plan['created']>3600:raise HTTPException(404,'Plan expired; preview again')
    manifest=plan['manifest']
    if not manifest:raise HTTPException(400,'Nothing to copy')
    begin('copy')
    opid=str(uuid.uuid4())
    with db() as c:c.execute('INSERT INTO operations VALUES (?,?,?,?,?)',(opid,datetime.now().isoformat(),plan['action'],'running','[]'))
    with mutex:job['total']=len(manifest)
    del plans[req.plan_id]
    threading.Thread(target=execute_worker,args=(opid,plan['action'],manifest),daemon=True).start()
    return {'operation_id':opid,'mode':'COPY ONLY'}

@app.get('/api/operations')
def operations():
    with db() as c:rows=[dict(x) for x in c.execute('SELECT id,created,action,status,manifest FROM operations ORDER BY created DESC LIMIT 30')]
    return {'operations':[{'id':x['id'],'created':x['created'],'action':x['action'],'status':x['status'],'copied':sum(1 for e in json.loads(x['manifest']) if e['status']=='copied')} for x in rows]}

@app.post('/api/undo')
def undo(req:UndoRequest):
    with mutex:
        if job['running']:raise HTTPException(409,'Wait for job to finish')
    with db() as c:
        row=c.execute('SELECT * FROM operations WHERE id=?',(req.operation_id,)).fetchone()
        if not row:raise HTTPException(404)
        entries=json.loads(row['manifest']);removed=0;skipped=0
        # Undo only removes copies that still match the source, never originals.
        for e in entries:
            if e['status']!='copied':continue
            src=Path(e['source']);target=Path(e['target'])
            try:
                if src.is_file() and target.is_file() and digest(src)==digest(target):
                    undo_target=target.parent/'Undo_Review'/target.name
                    undo_target.parent.mkdir(exist_ok=True)
                    if undo_target.exists():skipped+=1
                    else:target.rename(undo_target);removed+=1
                else:skipped+=1
            except OSError:skipped+=1
        c.execute('UPDATE operations SET status=? WHERE id=?',(f'undo: removed {removed}, skipped {skipped}',req.operation_id))
    return {'moved_to_undo_review':removed,'skipped':skipped,'warning':'No files deleted. Matching copies moved into Undo_Review subfolders. Changed copies skipped.'}

@app.get('/')
def home():
    p=DIST/'index.html'
    if not p.is_file():raise HTTPException(503,'Run npm install && npm run build in frontend')
    return FileResponse(p,media_type='text/html')
@app.get('/assets/{name}')
def assets(name:str):
    p=DIST/'assets'/name
    if not p.is_file():raise HTTPException(404)
    return FileResponse(p,media_type={'.js':'text/javascript','.css':'text/css'}.get(p.suffix,'application/octet-stream'))

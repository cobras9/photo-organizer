"""Read-only EXIF, duplicate and perceptual similarity analysis."""
import hashlib
import sqlite3
import threading
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from PIL import Image, ExifTags
import imagehash
from .main import DB, app, database, mutex, state
from fastapi import HTTPException

analysis_state = {'running':False,'phase':'idle','processed':0,'total':0,'errors':0}
analysis_lock = threading.Lock()

with database() as c:
    c.execute('CREATE TABLE IF NOT EXISTS metadata (path TEXT PRIMARY KEY, captured TEXT, date_source TEXT, phash TEXT, width INTEGER, height INTEGER, analyzed_size INTEGER, analyzed_mtime REAL)')
    c.execute('CREATE TABLE IF NOT EXISTS hashes (path TEXT PRIMARY KEY, sha256 TEXT, size INTEGER, mtime REAL)')
    c.execute('CREATE INDEX IF NOT EXISTS idx_hash ON hashes(sha256)')

def exif_date(image):
    try:
        exif=image.getexif()
        for tag in (36867,36868,306):
            value=exif.get(tag)
            if value:
                text=str(value).strip()
                try:
                    return datetime.strptime(text[:19],'%Y:%m:%d %H:%M:%S').isoformat(timespec='seconds')
                except ValueError: pass
    except Exception: pass
    return None

def metadata_worker():
    try:
        with database() as c:
            rows=c.execute("SELECT path,size,modified FROM media WHERE kind='photo'").fetchall()
            with analysis_lock: analysis_state.update(phase='photo metadata',total=len(rows),processed=0,errors=0)
            for row in rows:
                p=Path(row['path'])
                try:
                    # Skip unchanged files previously indexed successfully.
                    old=c.execute('SELECT analyzed_size,analyzed_mtime FROM metadata WHERE path=?',(str(p),)).fetchone()
                    if old and old['analyzed_size']==row['size'] and old['analyzed_mtime']==row['modified']:
                        pass
                    else:
                        st=p.stat()
                        with Image.open(p) as image:
                            captured=exif_date(image)
                            width,height=image.size
                            image.thumbnail((512,512))
                            phash=str(imagehash.phash(image.convert('RGB')))
                        c.execute('INSERT OR REPLACE INTO metadata VALUES (?,?,?,?,?,?,?,?)',(str(p),captured,'EXIF' if captured else 'unknown',phash,width,height,st.st_size,st.st_mtime))
                        c.commit()
                except Exception:
                    with analysis_lock: analysis_state['errors']+=1
                finally:
                    with analysis_lock: analysis_state['processed']+=1
    finally:
        with analysis_lock: analysis_state['running']=False;analysis_state['phase']='idle'

def hash_file(path):
    h=hashlib.sha256()
    with open(path,'rb') as f:
        for chunk in iter(lambda:f.read(1024*1024),b''): h.update(chunk)
    return h.hexdigest()

def duplicates_worker():
    try:
        with database() as c:
            rows=c.execute('SELECT path,size,modified FROM media WHERE size IN (SELECT size FROM media GROUP BY size HAVING COUNT(*)>1)').fetchall()
            with analysis_lock: analysis_state.update(phase='SHA-256',total=len(rows),processed=0,errors=0)
            for row in rows:
                try:
                    p=Path(row['path'])
                    st=p.stat()
                    old=c.execute('SELECT sha256,size,mtime FROM hashes WHERE path=?',(str(p),)).fetchone()
                    if not old or old['size']!=st.st_size or old['mtime']!=st.st_mtime:
                        digest=hash_file(p)
                        c.execute('INSERT OR REPLACE INTO hashes VALUES (?,?,?,?)',(str(p),digest,st.st_size,st.st_mtime))
                        c.commit()
                except Exception:
                    with analysis_lock: analysis_state['errors']+=1
                finally:
                    with analysis_lock: analysis_state['processed']+=1
    finally:
        with analysis_lock: analysis_state['running']=False;analysis_state['phase']='idle'

def start(worker):
    with mutex:
        if state['running']: raise HTTPException(409,'Wait for media scan to finish')
    with analysis_lock:
        if analysis_state['running']: raise HTTPException(409,'Analysis already running')
        analysis_state.update(running=True,processed=0,total=0,errors=0)
    threading.Thread(target=worker,daemon=True).start()
    return {'ok':True}

@app.post('/api/analyze/metadata')
def start_metadata(): return start(metadata_worker)

@app.post('/api/analyze/duplicates')
def start_duplicates(): return start(duplicates_worker)

@app.get('/api/analyze/status')
def analysis_status():
    with analysis_lock: return dict(analysis_state)

@app.get('/api/duplicates')
def duplicates(limit:int=30):
    if not 1<=limit<=100: raise HTTPException(400,'Invalid limit')
    with database() as c:
        rows=c.execute('SELECT sha256,COUNT(*) count,MAX(size) size FROM hashes GROUP BY sha256 HAVING COUNT(*)>1 ORDER BY (COUNT(*)-1)*MAX(size) DESC LIMIT ?',(limit,)).fetchall()
        groups=[]
        for r in rows:
            paths=[x[0] for x in c.execute('SELECT path FROM hashes WHERE sha256=? ORDER BY path',(r['sha256'],))]
            groups.append({'sha256':r['sha256'],'count':r['count'],'bytes_reclaimable':(r['count']-1)*r['size'],'paths':paths})
    return {'groups':groups,'note':'Review only. No files are deleted.'}

@app.get('/api/similar')
def similar(max_distance:int=6,limit:int=40):
    if not 0<=max_distance<=16 or not 1<=limit<=100: raise HTTPException(400,'Invalid parameters')
    with database() as c:
        rows=c.execute('SELECT path,phash,width,height FROM metadata WHERE phash IS NOT NULL ORDER BY path').fetchall()
    # Bucket by prefix for bounded candidate comparisons; near matches across buckets may be missed.
    buckets=defaultdict(list)
    for r in rows:
        try: buckets[r['phash'][:2]].append(r)
        except Exception: continue
    groups=[]
    for bucket in buckets.values():
        for i,a in enumerate(bucket):
            if len(groups)>=limit:break
            for b in bucket[i+1:]:
                dist=(int(a['phash'],16)^int(b['phash'],16)).bit_count()
                if 0<dist<=max_distance:
                    groups.append({'a':a['path'],'b':b['path'],'distance':dist,'a_pixels':a['width']*a['height'],'b_pixels':b['width']*b['height']})
                    if len(groups)>=limit:break
        if len(groups)>=limit:break
    return {'pairs':groups,'note':'Candidate matches only; prefix bucketing can miss some pairs. Review manually before deleting anything.'}

@app.get('/api/metadata/stats')
def metadata_stats():
    with database() as c:
        n=c.execute('SELECT COUNT(*) FROM metadata').fetchone()[0]
        exif=c.execute("SELECT COUNT(*) FROM metadata WHERE captured IS NOT NULL").fetchone()[0]
    return {'analyzed_photos':n,'exif_dates':exif}

@app.get('/api/metadata/samples')
def metadata_samples(limit:int=30):
    if not 1<=limit<=100: raise HTTPException(400,'Invalid limit')
    with database() as c:
        rows=[dict(r) for r in c.execute('SELECT path,captured,width,height FROM metadata WHERE captured IS NOT NULL ORDER BY captured DESC LIMIT ?',(limit,))]
    return {'items':rows}

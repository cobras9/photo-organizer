import os
import sqlite3
import threading
import time
from datetime import datetime
from pathlib import Path
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

BASE = Path(__file__).resolve().parents[2]
DB = BASE / 'data' / 'media.db'
WEB = BASE / 'frontend' / 'dist'
DB.parent.mkdir(exist_ok=True)
PHOTO = {'.jpg','.jpeg','.png','.heic','.heif','.gif','.webp','.tif','.tiff','.bmp','.raw','.cr2','.nef','.arw','.dng'}
VIDEO = {'.mp4','.mov','.avi','.mkv','.wmv','.m4v','.mts','.3gp','.mpg','.mpeg'}
state = {'running':False,'scanned':0,'indexed':0,'errors':0,'current':'','started':None}
lock = threading.Lock()
app = FastAPI(title='Photo Organizer - Read Only Index')

def connect():
    c=sqlite3.connect(DB,timeout=30)
    c.row_factory=sqlite3.Row
    c.execute('PRAGMA journal_mode=WAL')
    return c

with connect() as c:
    c.execute('CREATE TABLE IF NOT EXISTS media (path TEXT PRIMARY KEY, kind TEXT NOT NULL, size INTEGER NOT NULL, modified REAL NOT NULL, year INTEGER, month INTEGER, extension TEXT)')
    c.execute('CREATE INDEX IF NOT EXISTS media_date_idx ON media(year,month)')

class ScanRequest(BaseModel):
    paths: list[str]

stop_event=threading.Event()

def worker(roots):
    try:
        with connect() as c:
            pending=[]
            for root in roots:
                if stop_event.is_set(): break
                for folder, dirs, files in os.walk(root, onerror=lambda e: increment_error()):
                    if stop_event.is_set(): break
                    with lock: state['current']=folder
                    for filename in files:
                        if stop_event.is_set(): break
                        ext=Path(filename).suffix.lower()
                        if ext not in PHOTO and ext not in VIDEO: continue
                        path=os.path.join(folder,filename)
                        with lock: state['scanned']+=1
                        try:
                            s=os.stat(path)
                            dt=datetime.fromtimestamp(s.st_mtime)
                            pending.append((path,'photo' if ext in PHOTO else 'video',s.st_size,s.st_mtime,dt.year,dt.month,ext))
                            if len(pending)>=500:
                                c.executemany('INSERT OR REPLACE INTO media VALUES (?,?,?,?,?,?,?)',pending)
                                c.commit()
                                with lock: state['indexed']+=len(pending)
                                pending.clear()
                        except (OSError,ValueError,OverflowError): increment_error()
            if pending:
                c.executemany('INSERT OR REPLACE INTO media VALUES (?,?,?,?,?,?,?)',pending)
                c.commit()
                with lock: state['indexed']+=len(pending)
    finally:
        with lock: state['running']=False;state['current']=''

def increment_error():
    with lock: state['errors']+=1

@app.post('/api/scan')
def scan(req:ScanRequest):
    if not req.paths or len(req.paths)>20: raise HTTPException(400,'Provide 1 to 20 local folders')
    roots=[]
    for p in req.paths:
        path=Path(p).expanduser()
        if not path.is_dir(): raise HTTPException(400,f'Folder not found: {p}')
        roots.append(str(path.resolve()))
    with lock:
        if state['running']: raise HTTPException(409,'Scan already running')
        state.update(running=True,scanned=0,indexed=0,errors=0,current='',started=time.time())
        stop_event.clear()
    threading.Thread(target=worker,args=(roots,),daemon=True).start()
    return {'ok':True,'paths':roots}

@app.post('/api/stop')
def stop():
    stop_event.set()
    return {'ok':True}

@app.get('/api/status')
def status():
    with lock: return dict(state)

@app.get('/api/stats')
def stats():
    with connect() as c:
        totals=[dict(r) for r in c.execute('SELECT kind,COUNT(*) count,COALESCE(SUM(size),0) bytes FROM media GROUP BY kind')]
        years=[dict(r) for r in c.execute('SELECT year,kind,COUNT(*) count FROM media GROUP BY year,kind ORDER BY year DESC LIMIT 100')]
        return {'totals':totals,'years':years,'files':sum(x['count'] for x in totals)}

@app.get('/api/media')
def media(year:int|None=None,kind:str|None=None,month:int|None=None,page:int=1,page_size:int=50):
    if not 1<=page<=1000000 or not 1<=page_size<=100: raise HTTPException(400,'Invalid pagination')
    if kind is not None and kind not in ('photo','video'): raise HTTPException(400,'Invalid kind')
    if month is not None and not 1<=month<=12: raise HTTPException(400,'Invalid month')
    where=[];args=[]
    for key,val in [('year',year),('month',month),('kind',kind)]:
        if val is not None: where.append(key+'=?');args.append(val)
    clause=' WHERE '+' AND '.join(where) if where else ''
    with connect() as c:
        total=c.execute('SELECT COUNT(*) FROM media'+clause,args).fetchone()[0]
        rows=[dict(r) for r in c.execute('SELECT * FROM media'+clause+' ORDER BY year DESC,month DESC,path LIMIT ? OFFSET ?',args+[page_size,(page-1)*page_size])]
    return {'total':total,'page':page,'items':rows}

@app.get('/')
def home():
    file=WEB/'index.html'
    if not file.exists(): raise HTTPException(503,'Build frontend first: npm run build')
    return FileResponse(file)

@app.get('/assets/{filename}')
def asset(filename:str):
    file=WEB/'assets'/filename
    if not file.is_file(): raise HTTPException(404)
    return FileResponse(file)

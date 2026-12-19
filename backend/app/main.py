import os
import sqlite3
import threading
import time
from datetime import datetime
from pathlib import Path
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parents[2]
DB = ROOT / 'data' / 'media.db'
DIST = ROOT / 'frontend' / 'dist'
DB.parent.mkdir(exist_ok=True)
PHOTOS = {'.jpg', '.jpeg', '.png', '.heic', '.heif', '.gif', '.webp', '.tif', '.tiff', '.bmp', '.raw', '.cr2', '.nef', '.arw', '.dng'}
VIDEOS = {'.mp4', '.mov', '.avi', '.mkv', '.wmv', '.m4v', '.mts', '.3gp', '.mpg', '.mpeg'}
app = FastAPI(title='Photo Organizer')
mutex = threading.Lock()
stop_event = threading.Event()
state = dict(running=False, scanned=0, indexed=0, errors=0, current='', started=None)

def database():
    conn = sqlite3.connect(DB, timeout=30)
    conn.row_factory = sqlite3.Row
    return conn

with database() as conn:
    conn.execute('CREATE TABLE IF NOT EXISTS media (path TEXT PRIMARY KEY, kind TEXT NOT NULL, size INTEGER NOT NULL, modified REAL NOT NULL, year INTEGER NOT NULL, month INTEGER NOT NULL, extension TEXT NOT NULL)')
    conn.execute('CREATE INDEX IF NOT EXISTS idx_media_date ON media(year, month)')

class ScanRequest(BaseModel):
    paths: list[str]

def error():
    with mutex:
        state['errors'] += 1

def scan_worker(roots):
    try:
        with database() as conn:
            batch = []
            for root in roots:
                if stop_event.is_set(): break
                for folder, dirs, files in os.walk(root, onerror=lambda _: error()):
                    if stop_event.is_set(): break
                    with mutex: state['current'] = folder
                    for filename in files:
                        if stop_event.is_set(): break
                        suffix = Path(filename).suffix.lower()
                        if suffix not in PHOTOS and suffix not in VIDEOS: continue
                        with mutex: state['scanned'] += 1
                        full = os.path.join(folder, filename)
                        try:
                            st = os.stat(full)
                            dt = datetime.fromtimestamp(st.st_mtime)
                            batch.append((full, 'photo' if suffix in PHOTOS else 'video', st.st_size, st.st_mtime, dt.year, dt.month, suffix))
                            if len(batch) >= 500:
                                conn.executemany('INSERT OR REPLACE INTO media VALUES (?,?,?,?,?,?,?)', batch)
                                conn.commit()
                                with mutex: state['indexed'] += len(batch)
                                batch.clear()
                        except (OSError, ValueError, OverflowError): error()
            if batch:
                conn.executemany('INSERT OR REPLACE INTO media VALUES (?,?,?,?,?,?,?)', batch)
                conn.commit()
                with mutex: state['indexed'] += len(batch)
    except Exception:
        error()
    finally:
        with mutex:
            state['running'] = False
            state['current'] = ''

@app.post('/api/scan')
def start_scan(request: ScanRequest):
    if not 1 <= len(request.paths) <= 20:
        raise HTTPException(400, 'Choose 1 to 20 folders')
    roots = []
    for raw in request.paths:
        path = Path(raw).expanduser()
        if not path.is_dir(): raise HTTPException(400, f'Folder not found: {raw}')
        roots.append(str(path.resolve()))
    with mutex:
        if state['running']: raise HTTPException(409, 'Scan already running')
        state.update(running=True, scanned=0, indexed=0, errors=0, current='', started=time.time())
        stop_event.clear()
    threading.Thread(target=scan_worker, args=(roots,), daemon=True).start()
    return {'ok': True, 'paths': roots}

@app.post('/api/stop')
def stop_scan():
    stop_event.set()
    return {'ok': True}

@app.get('/api/status')
def get_status():
    with mutex: return dict(state)

@app.get('/api/stats')
def get_stats():
    with database() as conn:
        totals = [dict(r) for r in conn.execute('SELECT kind, COUNT(*) count, COALESCE(SUM(size),0) bytes FROM media GROUP BY kind')]
        years = [dict(r) for r in conn.execute('SELECT year, kind, COUNT(*) count FROM media GROUP BY year,kind ORDER BY year DESC LIMIT 100')]
    return {'totals': totals, 'years': years, 'files': sum(x['count'] for x in totals)}

@app.get('/api/media')
def get_media(year: int | None = None, kind: str | None = None, month: int | None = None, page: int = 1, page_size: int = 50):
    if page < 1 or page_size < 1 or page_size > 100: raise HTTPException(400, 'Invalid pagination')
    if kind is not None and kind not in ('photo', 'video'): raise HTTPException(400, 'Invalid kind')
    if month is not None and not 1 <= month <= 12: raise HTTPException(400, 'Invalid month')
    conditions, params = [], []
    for column, value in (('year', year), ('month', month), ('kind', kind)):
        if value is not None:
            conditions.append(column + '=?')
            params.append(value)
    clause = ' WHERE ' + ' AND '.join(conditions) if conditions else ''
    with database() as conn:
        count = conn.execute('SELECT COUNT(*) FROM media' + clause, params).fetchone()[0]
        rows = [dict(row) for row in conn.execute('SELECT * FROM media' + clause + ' ORDER BY year DESC,month DESC,path LIMIT ? OFFSET ?', params + [page_size, (page - 1) * page_size])]
    return {'total': count, 'page': page, 'items': rows}

@app.get('/')
def home():
    page = DIST / 'index.html'
    if not page.is_file(): raise HTTPException(503, 'Frontend missing. Run npm install && npm run build in frontend.')
    return FileResponse(page, media_type='text/html')

@app.get('/assets/{filename}')
def assets(filename: str):
    # Explicit MIME types fix Windows environments where .js is served as text/plain.
    file = DIST / 'assets' / filename
    if not file.is_file(): raise HTTPException(404, 'Asset not found')
    types = {'.js': 'text/javascript', '.css': 'text/css', '.svg': 'image/svg+xml'}
    return FileResponse(file, media_type=types.get(file.suffix.lower(), 'application/octet-stream'))

# Register analysis endpoints after defining core endpoints.
from . import analysis  # noqa: E402,F401

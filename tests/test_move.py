import time
from pathlib import Path
from fastapi.testclient import TestClient
from PIL import Image
import backend.main as module
from backend.main import app

def wait(c):
 for _ in range(200):
  if not c.get('/api/status').json()['running']:return
  time.sleep(.03)
 raise AssertionError('Timed out')

def test_move_overwrite_and_ignore_other(tmp_path, monkeypatch):
 src=tmp_path/'source';src.mkdir();out=tmp_path/'sorted';out.mkdir()
 Image.new('RGB',(40,40),'red').save(src/'photo.jpg')
 (src/'video.mp4').write_bytes(b'fake video')
 (src/'notes.pdf').write_bytes(b'fake pdf')
 monkeypatch.setattr(module,'same_volume',lambda a,b: True)
 module.DB=tmp_path/'test_media.db'
 with module.db() as conn:
  conn.executescript('CREATE TABLE media(path TEXT PRIMARY KEY,kind TEXT,size INTEGER,mtime REAL,year INTEGER,month INTEGER,captured TEXT,extension TEXT);CREATE TABLE operations(id TEXT PRIMARY KEY,created TEXT,action TEXT,status TEXT,manifest TEXT);')
 c=TestClient(app)
 assert c.post('/api/scan',json={'paths':[str(src)],'exclude_destinations':[str(out)]}).status_code==200
 wait(c)
 p=c.post('/api/plan',json={'destination':str(out),'include_other':False,'overwrite':True})
 assert p.status_code==200,p.text
 plan=p.json();assert plan['count']>=2
 assert all('/Other/' not in x['target'] for x in plan['samples'])
 # The sandbox assigns different device IDs to individual files; simulate rename for test only.
 import shutil,os
 def simulated_replace(a,b):
  shutil.copy2(a,b);os.unlink(a)
 monkeypatch.setattr(module.os,'replace',simulated_replace)
 r=c.post('/api/execute',json={'plan_id':plan['plan_id'],'confirm_backup':True,'confirm_move':True})
 assert r.status_code==200,r.text
 wait(c)
 assert list((out/'Photos').rglob('photo.jpg'))
 assert list((out/'Videos').rglob('video.mp4'))
 assert (src/'notes.pdf').exists()
 assert not (src/'photo.jpg').exists()
 # Second run with the same name overwrites the previously sorted image.
 Image.new('RGB',(40,40),'blue').save(src/'photo.jpg')
 assert c.post('/api/scan',json={'paths':[str(src)],'exclude_destinations':[str(out)]}).status_code==200
 wait(c)
 plan2=c.post('/api/plan',json={'destination':str(out),'overwrite':True}).json()
 assert plan2['count']>=1
 r2=c.post('/api/execute',json={'plan_id':plan2['plan_id'],'confirm_backup':True,'confirm_move':True})
 assert r2.status_code==200
 wait(c)
 dest=list((out/'Photos').rglob('photo.jpg'))[0]
 assert Image.open(dest).getpixel((0,0))[2]>200
 # Undo skips overwritten target; the previous version cannot be restored without backup.
 u=c.post('/api/undo',json={'operation_id':r2.json()['operation_id']})
 assert u.status_code==200
 assert dest.exists()

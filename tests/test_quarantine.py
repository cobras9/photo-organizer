import time
from PIL import Image
from fastapi.testclient import TestClient
from backend.main import app

def wait(c):
 for _ in range(200):
  if not c.get('/api/status').json()['running']:return
  time.sleep(.04)
 raise AssertionError('Job timed out')

def test_blur_move_and_restore(tmp_path):
 c=TestClient(app)
 folder=tmp_path/'photos';folder.mkdir()
 photo=folder/'test_blurry.jpg'
 Image.new('RGB',(128,128),(120,120,120)).save(photo)
 assert c.post('/api/scan',json={'paths':[str(folder)]}).status_code==200
 wait(c)
 assert c.post('/api/analyze').status_code==200
 wait(c)
 destination=tmp_path/'review'
 p=c.post('/api/plan',json={'action':'blur_quarantine','destination':str(destination),'blur_threshold':40})
 assert p.status_code==200,p.text
 plan=p.json();assert plan['count']>=1
 assert photo.exists() and not destination.exists()
 denied=c.post('/api/execute',json={'plan_id':plan['plan_id'],'confirm_backup':True,'confirm_move':False})
 assert denied.status_code==400
 r=c.post('/api/execute',json={'plan_id':plan['plan_id'],'confirm_backup':True,'confirm_move':True})
 assert r.status_code==200,r.text
 wait(c)
 assert not photo.exists()
 assert list(destination.rglob('*.jpg'))
 undo=c.post('/api/undo',json={'operation_id':r.json()['operation_id']})
 assert undo.status_code==200,undo.text
 assert photo.exists()

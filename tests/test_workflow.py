"""Integration smoke test. Run from project root: python -m pytest tests -q"""
import time
from pathlib import Path
from fastapi.testclient import TestClient
from PIL import Image
from backend.main import app

def wait(c):
    for _ in range(100):
        if not c.get('/api/status').json()['running']:return
        time.sleep(.05)
    raise AssertionError('job timed out')

def test_scan_duplicates_copy_undo(tmp_path):
    source=tmp_path/'source';source.mkdir()
    Image.new('RGB',(64,64),(255,0,0)).save(source/'a.jpg')
    (source/'b.jpg').write_bytes((source/'a.jpg').read_bytes())
    destination=tmp_path/'review'
    c=TestClient(app)
    assert c.post('/api/scan',json={'paths':[str(source)]}).status_code==200
    wait(c)
    assert c.post('/api/analyze').status_code==200
    wait(c)
    assert c.post('/api/hash').status_code==200
    wait(c)
    groups=c.get('/api/duplicates').json()['groups']
    assert any(g['count']>=2 for g in groups)
    plan=c.post('/api/plan',json={'action':'quarantine_duplicates','destination':str(destination)}).json()
    assert plan['count']>=1
    assert not destination.exists()
    result=c.post('/api/execute',json={'plan_id':plan['plan_id'],'confirm_backup':True})
    assert result.status_code==200
    wait(c)
    assert (source/'a.jpg').exists() and (source/'b.jpg').exists()
    assert list(destination.rglob('*.jpg'))
    undo=c.post('/api/undo',json={'operation_id':result.json()['operation_id']})
    assert undo.status_code==200
    assert undo.json()['moved_to_undo_review']>=1
    assert (source/'a.jpg').exists() and (source/'b.jpg').exists()

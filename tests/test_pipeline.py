"""Sandbox functional test: mocked rename because sandbox file mounts differ."""
import tempfile,sys,shutil,time
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend import main as m

def run():
 with tempfile.TemporaryDirectory() as tmp:
  root=Path(tmp);src=root/'source';dest=root/'destination';src.mkdir();dest.mkdir()
  (src/'one.jpg').write_bytes(b'same bytes');(src/'two.jpg').write_bytes(b'same bytes');(src/'note.txt').write_bytes(b'other bytes')
  jid='test'+str(time.time_ns())
  with m.db() as c:c.execute('INSERT INTO jobs VALUES(?,?,?,?,?,?)',(jid,'now','running','[]',str(dest),'{}'))
  def rename(a,b):shutil.copy2(a,b);Path(a).unlink()
  m.state.update(running=True,processed=0,moved=0,duplicates=0,skipped=0,errors=0)
  with patch.object(m,'same_volume',return_value=True),patch.object(m.os,'rename',side_effect=rename):m.worker(jid,[src],dest,True)
  assert not list(src.iterdir())
  assert len(list((dest/'Photos'/'Unknown_Date').iterdir()))==1
  assert len(list((dest/'Review_Duplicates'/'photo').iterdir()))==1
  assert (dest/'non-media'/'note.txt').exists()
  with m.db() as c: statuses=[r[0] for r in c.execute('SELECT status FROM move_log WHERE job_id=?',(jid,))]
  assert statuses.count('duplicate')==1 and statuses.count('moved')==2,statuses
  print('PASS simulated pipeline: auto mkdir, SHA256 duplicate review, post-move verification, per-file logs')
if __name__=='__main__':run()

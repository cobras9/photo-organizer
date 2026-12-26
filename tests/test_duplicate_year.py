"""Integration-style test. Sandbox mocks rename due to isolated file mounts."""
import tempfile,sys,shutil,time
from pathlib import Path
from unittest.mock import patch
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend import main as m

def test():
 with tempfile.TemporaryDirectory() as td:
  root=Path(td);src=root/'source';dest=root/'organized';src.mkdir();dest.mkdir()
  def make(path,year):
   ex=Image.Exif();ex[36867]=f'{year}:06:10 10:00:00';Image.new('RGB',(24,24),'red').save(path,exif=ex)
  # Existing indexed original + two identical copies with the same filename in separate folders.
  original=dest/'Photos'/'2021'/'original.jpg';original.parent.mkdir(parents=True);make(original,2021)
  for folder in ('a','b'):
   d=src/folder;d.mkdir();shutil.copyfile(original,d/'IMG_001.jpg')
  with m.db() as c:c.execute('INSERT OR REPLACE INTO media(path,kind,size,sha256) VALUES(?,?,?,?)',(str(original),'photo',original.stat().st_size,m.digest(original)))
  jid='test-'+str(time.time_ns())
  with m.db() as c:c.execute('INSERT INTO jobs VALUES(?,?,?,?,?,?)',(jid,'now','running','[]',str(dest),'{}'))
  def simulated_rename(a,b):shutil.copy2(a,b);Path(a).unlink()
  m.state.update(running=True,processed=0,moved=0,duplicates=0,skipped=0,errors=0)
  with patch.object(m,'same_volume',return_value=True),patch.object(m.os,'rename',side_effect=simulated_rename):m.worker(jid,[src],dest,False)
  review=dest/'Review_Duplicates'/'Photos'/'2021'
  assert (review/'IMG_001.jpg').is_file()
  assert (review/'Conflict_001'/'IMG_001.jpg').is_file()
  assert not (src/'a'/'IMG_001.jpg').exists() and not (src/'b'/'IMG_001.jpg').exists()
  with m.db() as c:
   rows=[dict(r) for r in c.execute('SELECT status,target FROM move_log WHERE job_id=?',(jid,))]
   undo=c.execute('SELECT COUNT(*) FROM tool_moves WHERE operation=?',('organize_duplicate',)).fetchone()[0]
  assert [r['status'] for r in rows]==['duplicate','duplicate'],rows
  assert undo>=2
  print('PASS: EXIF year, preserved filename, Conflict_001, duplicate log and undo tracking')
if __name__=='__main__':test()

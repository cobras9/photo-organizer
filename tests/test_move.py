import tempfile,time,sys
from pathlib import Path
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend import main as m

def run():
 with tempfile.TemporaryDirectory() as td:
  base=Path(td); src=base/'source'; dst=base/'organized';src.mkdir();dst.mkdir()
  Image.new('RGB',(16,16),'red').save(src/'a.jpg')
  (src/'clip.mp4').write_bytes(b'test video')
  (src/'notes.txt').write_text('test')
  (src/'other.jpeg').write_bytes(b'not a valid image')
  (src/'a.png').write_bytes(b'not a valid image')
  jid='test-'+str(time.time_ns())
  with m.db() as c:c.execute('INSERT INTO jobs VALUES(?,?,?,?,?,?)',(jid,'now','running','[]',str(dst),'{}'))
  m.state.update(running=True,processed=0,moved=0,skipped=0,errors=0)
  m.move_worker(jid,[src],dst,True)
  assert not any(src.iterdir()),'source should be empty'
  assert (dst/'Photos'/'Unknown_Date'/'a.jpg').exists()
  assert (dst/'Videos'/'Unknown_Date'/'clip.mp4').exists()
  assert (dst/'non-media'/'notes.txt').exists()
  with m.db() as c:
   statuses=[r[0] for r in c.execute('SELECT status FROM move_log WHERE job_id=?',(jid,))]
  assert statuses==['moved']*5,statuses
  print('PASS: cut moves, non-media, logs, source emptied')
if __name__=='__main__':run()

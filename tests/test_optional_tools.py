import tempfile,sys,shutil,time
from pathlib import Path
from unittest.mock import patch
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend import main as m
from backend import optional_tools as t

def test():
 with tempfile.TemporaryDirectory() as tmp:
  base=Path(tmp);p=base/'one.jpg';q=base/'two.jpg';Image.new('RGB',(80,80),'blue').save(p);Image.new('RGB',(80,80),'blue').save(q)
  with m.db() as c:
   for f in (p,q):c.execute('INSERT OR REPLACE INTO media(path,kind,size,sha256) VALUES(?,?,?,?)',(str(f),'photo',f.stat().st_size,m.digest(f)))
  assert t.photos()['items']
  assert len(t.thumbnail(str(p)).body)>0
  assert t.similar(str(p))['matches'][0]['path']==str(q)
  assert 'edge_variance' in t.blur(str(p))
  assert Path(t.sharpen(t.PhotoRequest(path=str(p)))['enhanced']).exists()
  def move(a,b):shutil.copy2(a,b);Path(a).unlink()
  with patch.object(m,'same_volume',return_value=True),patch.object(t.os,'rename',side_effect=move):
   result=t.review_similar(t.ReviewRequest(keep=str(p),move=[str(q)],review_root=str(base/'review')))
   assert not result['results'][0].get('error'),result
   moves=t.moves()['items'];move_id=moves[0]['id']
   assert not q.exists()
   restored=t.undo(move_id)
   assert restored['restored']==str(q) and q.exists()
  print('PASS pHash, thumbnail, blur, sharpen copy, review move and undo (simulated filesystem rename)')
if __name__=='__main__':test()

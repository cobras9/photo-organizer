"""Optional image review and reversible move operations for Photo Organizer."""
import hashlib,io,os,sqlite3,uuid
from datetime import datetime,timezone
from pathlib import Path
from fastapi import APIRouter,HTTPException
from fastapi.responses import Response
from pydantic import BaseModel
from PIL import Image,ImageFilter,ImageOps,ImageStat
import imagehash
from . import main as core
router=APIRouter(prefix='/api/tools')
with core.db() as c:
 c.execute('''CREATE TABLE IF NOT EXISTS tool_moves(id INTEGER PRIMARY KEY AUTOINCREMENT,source TEXT NOT NULL,target TEXT NOT NULL,operation TEXT NOT NULL,created TEXT NOT NULL,undone INTEGER NOT NULL DEFAULT 0)''')

def inside_index(path):
 p=Path(path).resolve()
 with core.db() as c:
  row=c.execute('SELECT path FROM media WHERE path=?',(str(p),)).fetchone()
 if not row or not p.is_file():raise HTTPException(404,'Indexed file not found; scan and move it first')
 return p

def open_photo(path):
 p=inside_index(path)
 if p.suffix.lower() not in core.PHOTOS:raise HTTPException(400,'Not a supported photo')
 return p

def record_move(src,target,operation):
 if not core.same_volume(src,target):raise HTTPException(400,'Cross-volume CUT is not supported')
 target.parent.mkdir(parents=True,exist_ok=True)
 if not target.parent.is_dir():raise HTTPException(500,'Target directory could not be created')
 target=core.unique(target,src)
 before=core.digest(src)
 os.rename(src,target)
 if src.exists() or not target.is_file() or core.digest(target)!=before:raise HTTPException(500,'Move verification failed; inspect both paths')
 with core.db() as c:
  c.execute('UPDATE media SET path=? WHERE path=?',(str(target),str(src)))
  c.execute('INSERT INTO tool_moves(source,target,operation,created) VALUES(?,?,?,?)',(str(src),str(target),operation,datetime.now(timezone.utc).isoformat()))
 return str(target)

@router.get('/photos')
def photos(limit:int=250,offset:int=0):
 with core.db() as c:
  rows=c.execute("SELECT path,year,size FROM media WHERE kind='photo' ORDER BY path LIMIT ? OFFSET ?",(min(max(limit,1),500),max(offset,0))).fetchall()
 return {'items':[dict(r) for r in rows]}
@router.get('/thumbnail')
def thumbnail(path:str):
 p=open_photo(path)
 try:
  with Image.open(p) as im:
   im=ImageOps.exif_transpose(im);im.thumbnail((360,300));out=io.BytesIO();im.convert('RGB').save(out,'JPEG',quality=80)
  return Response(out.getvalue(),media_type='image/jpeg')
 except Exception as e:raise HTTPException(422,f'Cannot decode image: {e}')
@router.get('/similar')
def similar(path:str,threshold:int=8,limit:int=2000):
 target=open_photo(path)
 try:
  with Image.open(target) as im:ref=imagehash.phash(ImageOps.exif_transpose(im))
 except Exception as e:raise HTTPException(422,str(e))
 matches=[]
 with core.db() as c:rows=c.execute("SELECT path FROM media WHERE kind='photo' AND path!=? LIMIT ?",(str(target),min(max(limit,1),10000))).fetchall()
 for row in rows:
  p=Path(row['path'])
  if not p.is_file():continue
  try:
   with Image.open(p) as im:distance=ref-imagehash.phash(ImageOps.exif_transpose(im))
   if distance<=max(0,min(threshold,32)):matches.append({'path':str(p),'distance':distance})
  except Exception:continue
 matches.sort(key=lambda r:r['distance'])
 return {'reference':str(target),'matches':matches[:100],'searched':len(rows),'note':'pHash candidate search, not guaranteed complete'}
@router.get('/blur')
def blur(path:str):
 p=open_photo(path)
 try:
  with Image.open(p) as im:
   im=ImageOps.exif_transpose(im).convert('L');im.thumbnail((1024,1024));edges=im.filter(ImageFilter.FIND_EDGES)
   score=ImageStat.Stat(edges).var[0]
  return {'path':str(p),'edge_variance':round(score,2),'note':'Relative edge score; not a universal blur classifier'}
 except Exception as e:raise HTTPException(422,str(e))
class PhotoRequest(BaseModel):
 path:str
@router.post('/sharpen')
def sharpen(req:PhotoRequest):
 p=open_photo(req.path);output=p.parent/'Enhanced_Review';output.mkdir(parents=True,exist_ok=True)
 target=core.unique(output/(p.stem+'_enhanced.jpg'),p)
 try:
  with Image.open(p) as im:
   im=ImageOps.exif_transpose(im).convert('RGB').filter(ImageFilter.UnsharpMask(radius=2,percent=135,threshold=3));im.save(target,'JPEG',quality=94)
  return {'enhanced':str(target),'original':str(p),'note':'Generated enhanced copy; original unchanged'}
 except Exception as e:raise HTTPException(422,str(e))
class ReviewRequest(BaseModel):
 keep:str;move:list[str];review_root:str
@router.post('/review-similar')
def review_similar(req:ReviewRequest):
 keep=open_photo(req.keep);dest=Path(req.review_root).resolve()
 if not req.move or len(req.move)>100:raise HTTPException(400,'Choose 1-100 files')
 if dest==Path(dest.anchor):raise HTTPException(400,'Review root cannot be drive root')
 results=[]
 for path in req.move:
  p=open_photo(path)
  if p==keep:raise HTTPException(400,'Keep file cannot be moved')
  try:results.append({'source':str(p),'target':record_move(p,dest/'Similar_Review'/p.name,'similar_review')})
  except Exception as e:results.append({'source':str(p),'error':str(e)})
 return {'results':results}
@router.get('/moves')
def moves():
 with core.db() as c:return {'items':[dict(r) for r in c.execute('SELECT * FROM tool_moves ORDER BY id DESC LIMIT 100')]}
@router.post('/undo/{move_id}')
def undo(move_id:int):
 with core.db() as c:
  r=c.execute('SELECT * FROM tool_moves WHERE id=?',(move_id,)).fetchone()
  if not r:raise HTTPException(404,'Move not found')
  if r['undone']:raise HTTPException(409,'Already undone')
  src=Path(r['source']);target=Path(r['target'])
  if src.exists():raise HTTPException(409,'Original path occupied; cannot undo safely')
  if not target.is_file():raise HTTPException(409,'Moved file missing')
  if not core.same_volume(target,src):raise HTTPException(400,'Cross-volume undo not supported')
  src.parent.mkdir(parents=True,exist_ok=True)
  checksum=core.digest(target);os.rename(target,src)
  if target.exists() or not src.exists() or core.digest(src)!=checksum:raise HTTPException(500,'Undo verification failed')
  c.execute('UPDATE media SET path=? WHERE path=?',(str(src),str(target)))
  c.execute('UPDATE tool_moves SET undone=1 WHERE id=?',(move_id,))
 return {'restored':str(src)}

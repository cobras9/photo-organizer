import {useEffect, useState} from 'react';
import {createRoot} from 'react-dom/client';
import './style.css';

type Media = {path:string; kind:string; size:number; year:number; month:number};
type Stats = {files:number; totals:{kind:string;count:number;bytes:number}[]; years:{year:number;kind:string;count:number}[]};
type Status = {running:boolean;scanned:number;indexed:number;errors:number;current:string};
const fmt = (n:number) => n < 1024 ? `${n} B` : n < 1048576 ? `${(n/1024).toFixed(1)} KB` : n < 1073741824 ? `${(n/1048576).toFixed(1)} MB` : `${(n/1073741824).toFixed(2)} GB`;
async function api<T>(url:string, init?:RequestInit):Promise<T> {
  const response=await fetch(url,init);
  const data=await response.json();
  if(!response.ok) throw new Error(data.detail || `HTTP ${response.status}`);
  return data as T;
}
function App(){
  const [paths,setPaths]=useState('D:\\Photos');
  const [stats,setStats]=useState<Stats>({files:0,totals:[],years:[]});
  const [status,setStatus]=useState<Status>({running:false,scanned:0,indexed:0,errors:0,current:''});
  const [items,setItems]=useState<Media[]>([]);
  const [total,setTotal]=useState(0);
  const [year,setYear]=useState('');
  const [kind,setKind]=useState('');
  const [page,setPage]=useState(1);
  const [message,setMessage]=useState('');
  const [analysis,setAnalysis]=useState<{running:boolean;phase:string;processed:number;total:number;errors:number}>({running:false,phase:'idle',processed:0,total:0,errors:0});
  const [duplicates,setDuplicates]=useState<{sha256:string;count:number;bytes_reclaimable:number;paths:string[]}[]>([]);
  const [similar,setSimilar]=useState<{a:string;b:string;distance:number;a_pixels:number;b_pixels:number}[]>([]);
  const [metadata,setMetadata]=useState<{path:string;captured:string;width:number;height:number}[]>([]);
  const [metaCount,setMetaCount]=useState({analyzed_photos:0,exif_dates:0});
  async function loadAnalysis(){try{
    const [s,d,m,e]=await Promise.all([
      api<typeof analysis>('/api/analyze/status'),
      api<{groups:typeof duplicates}>('/api/duplicates'),
      api<{pairs:typeof similar}>('/api/similar'),
      api<typeof metaCount>('/api/metadata/stats')]);
    setAnalysis(s);setDuplicates(d.groups);setSimilar(m.pairs);setMetaCount(e);
    const samples=await api<{items:typeof metadata}>('/api/metadata/samples');setMetadata(samples.items);
  }catch(e){setMessage(String(e))}}
  useEffect(()=>{loadAnalysis();const timer=window.setInterval(loadAnalysis,5000);return ()=>clearInterval(timer)},[]);
  async function runAnalysis(endpoint:string){try{
    setMessage('');await api(endpoint,{method:'POST'});setMessage('分析已開始，請等待完成');loadAnalysis();
  }catch(e){setMessage(String(e))}}

  useEffect(()=>{
    let alive=true;
    async function refresh(){try{
      const [s,t]=await Promise.all([api<Status>('/api/status'),api<Stats>('/api/stats')]);
      if(alive){setStatus(s);setStats(t)}
    }catch(e){if(alive)setMessage(String(e))}}
    refresh();const timer=window.setInterval(refresh,2500);
    return ()=>{alive=false;clearInterval(timer)};
  },[]);
  useEffect(()=>{
    let alive=true;
    const params=new URLSearchParams({page:String(page),page_size:'50'});
    if(year)params.set('year',year);
    if(kind)params.set('kind',kind);
    api<{total:number;items:Media[]}>('/api/media?'+params).then(d=>{if(alive){setTotal(d.total);setItems(d.items)}}).catch(e=>{if(alive)setMessage(String(e))});
    return ()=>{alive=false};
  },[page,year,kind,stats.files]);
  async function start(){try{
    setMessage('');
    await api('/api/scan',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({paths:paths.split('\n').map(p=>p.trim()).filter(Boolean)})});
    setMessage('掃描已開始');
  }catch(e){setMessage(String(e))}}
  async function stop(){try{await api('/api/stop',{method:'POST'});setMessage('已要求停止')}catch(e){setMessage(String(e))}}
  return <main>
    <header><h1>📷 Photo Organizer</h1><span className="badge">Milestone 1 · Read-only</span></header>
    <p className="muted">照片與影片保留在 Windows 原始硬碟。此版本只建立索引，不搬移、不刪除。</p>
    <section><h2>掃描 Windows 資料夾</h2><label htmlFor="paths">資料夾路徑，每行一個</label>
      <textarea id="paths" rows={3} value={paths} onChange={e=>setPaths(e.target.value)} />
      <div className="row"><button onClick={start} disabled={status.running}>開始掃描</button><button className="secondary" onClick={stop} disabled={!status.running}>停止掃描</button><span>{status.running?'掃描中':'閒置'} · 本次已索引 {status.indexed} · 錯誤 {status.errors}</span></div>
      <small>{status.current}</small>{message&&<p role="status" className="message">{message}</p>}
    </section>
    <div className="cards">{(['photo','video'] as const).map(k=>{const x=stats.totals.find(t=>t.kind===k);return <article key={k}><span>{k==='photo'?'照片':'影片'}</span><strong>{(x?.count||0).toLocaleString()}</strong><small>{fmt(x?.bytes||0)}</small></article>})}<article><span>索引總數</span><strong>{stats.files.toLocaleString()}</strong><small>SQLite</small></article></div>
    <section><h2>年份分布</h2><div className="row">{stats.years.map(x=><button key={`${x.year}-${x.kind}`} className="chip" onClick={()=>{setYear(String(x.year));setKind(x.kind);setPage(1)}}>{x.year} · {x.kind==='photo'?'照片':'影片'}：{x.count}</button>)}</div><p className="muted">目前使用檔案修改日期，尚非 EXIF 拍攝日期。</p></section>
    <section><h2>媒體索引</h2><div className="row"><label>年份 <input type="number" placeholder="全部" value={year} onChange={e=>{setYear(e.target.value);setPage(1)}}/></label><label>類型 <select value={kind} onChange={e=>{setKind(e.target.value);setPage(1)}}><option value="">全部</option><option value="photo">照片</option><option value="video">影片</option></select></label><span>共 {total.toLocaleString()} 筆</span></div>
      <div className="scroll"><table><thead><tr><th>路徑</th><th>類型</th><th>年月</th><th>大小</th></tr></thead><tbody>{items.map(x=><tr key={x.path}><td>{x.path}</td><td>{x.kind}</td><td>{x.year}-{String(x.month).padStart(2,'0')}</td><td>{fmt(x.size)}</td></tr>)}</tbody></table></div>
      <div className="row"><button className="secondary" disabled={page===1} onClick={()=>setPage(p=>p-1)}>上一頁</button><span>第 {page} 頁</span><button className="secondary" disabled={page*50>=total} onClick={()=>setPage(p=>p+1)}>下一頁</button></div>
    </section>
    <section><h2>EXIF 拍攝日期與相似照片</h2><p className="muted">讀取支援的照片格式，建立 EXIF 日期、解析度與 pHash。HEIC/RAW 可能需要額外解碼器。影片尚未讀取拍攝日期。</p>
      <div className="row"><button disabled={analysis.running||status.running} onClick={()=>runAnalysis('/api/analyze/metadata')}>分析照片 Metadata</button><span>已分析 {metaCount.analyzed_photos} 張 · 有 EXIF 日期 {metaCount.exif_dates} 張</span></div>
      <p>{analysis.running?`${analysis.phase}: ${analysis.processed}/${analysis.total}，錯誤 ${analysis.errors}`:'分析閒置'}</p>
      <h3>拍攝日期樣本</h3><div className="scroll"><table><thead><tr><th>路徑</th><th>EXIF 拍攝時間</th><th>解析度</th></tr></thead><tbody>{metadata.map(x=><tr key={x.path}><td>{x.path}</td><td>{x.captured}</td><td>{x.width} × {x.height}</td></tr>)}</tbody></table></div>
      <h3>相似照片候選（pHash）</h3><p className="muted">僅比較部分雜湊桶，可能漏掉相似照片。像素數不等於照片品質。</p><div className="scroll"><table><thead><tr><th>照片 A</th><th>照片 B</th><th>距離</th></tr></thead><tbody>{similar.map((x,i)=><tr key={i}><td>{x.a}</td><td>{x.b}</td><td>{x.distance}</td></tr>)}</tbody></table></div>
    </section>
    <section><h2>完全重複檔案（SHA-256）</h2><p className="muted">只對相同大小的候選檔案計算雜湊，可能耗時。只列出重複組，不刪除任何檔案。</p><button disabled={analysis.running||status.running} onClick={()=>runAnalysis('/api/analyze/duplicates')}>分析完全重複檔案</button>
      {duplicates.map(x=><article key={x.sha256}><strong>{x.count} 個相同檔案 · 可人工檢查約 {fmt(x.bytes_reclaimable)}</strong><ul>{x.paths.map(p=><li key={p}>{p}</li>)}</ul></article>)}
    </section><footer>僅供可信任的家用網路使用。此版本沒有登入驗證，也不顯示照片縮圖。</footer>
  </main>;
}
createRoot(document.getElementById('root')!).render(<App/>);

import {useEffect,useState} from 'react';
export type Diagnostic={time:string;method:string;url:string;status:number;requestId:string;message:string;body:string};
export class ApiError extends Error{constructor(public diagnostic:Diagnostic){super(diagnostic.message);this.name='ApiError'}}
const HISTORY:Diagnostic[]=[];
export async function safeApi<T>(url:string,body?:object):Promise<T>{
  const method=body?'POST':'GET';let response:Response;
  try{response=await fetch(url,body?{method,headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:undefined)}
  catch(err){throw report({time:new Date().toISOString(),method,url,status:0,requestId:'',message:'Network error: cannot reach the server',body:String(err)})}
  const text=await response.text();let data:any;
  try{data=text?JSON.parse(text):null}
  catch{throw report({time:new Date().toISOString(),method,url,status:response.status,requestId:response.headers.get('X-Request-ID')||'',message:'Server returned non-JSON content. Check FastAPI console.',body:text.slice(0,2000)})}
  if(!response.ok){const detail=data?.error?.message||data?.detail||data?.message||`HTTP ${response.status}`;
    throw report({time:new Date().toISOString(),method,url,status:response.status,requestId:data?.error?.request_id||response.headers.get('X-Request-ID')||'',message:typeof detail==='string'?detail:JSON.stringify(detail),body:text.slice(0,2000)})}
  return data as T;
}
function report(d:Diagnostic){HISTORY.unshift(d);HISTORY.splice(30);window.dispatchEvent(new CustomEvent('photo-organizer-api-error',{detail:d}));return new ApiError(d)}
export function ErrorPanel(){const[items,setItems]=useState<Diagnostic[]>([...HISTORY]);const[expanded,setExpanded]=useState(false);useEffect(()=>{const fn=()=>{setItems([...HISTORY]);setExpanded(true)};window.addEventListener('photo-organizer-api-error',fn);return()=>window.removeEventListener('photo-organizer-api-error',fn)},[]);
 const download=()=>{const blob=new Blob([JSON.stringify(items,null,2)],{type:'application/json'});const a=document.createElement('a');a.href=URL.createObjectURL(blob);a.download='photo-organizer-errors.json';a.click();URL.revokeObjectURL(a.href)};
 if(!items.length)return null;return <section style={{border:'2px solid #c0392b',background:'#fff8f6',color:'#63251f',padding:16,borderRadius:12,margin:'18px 0'}} aria-live="polite"><h2 style={{marginTop:0}}>⚠️ 錯誤診斷中心 ({items.length})</h2><p><strong>{items[0].message}</strong></p><p>HTTP {items[0].status||'Network'} · {items[0].method} {items[0].url} · Request ID: {items[0].requestId||'N/A'}</p><div style={{display:'flex',gap:8,flexWrap:'wrap'}}><button type="button" onClick={()=>setExpanded(!expanded)}>{expanded?'收起詳細資料':'展開詳細資料'}</button><button type="button" onClick={download}>下載錯誤報告 JSON</button><button type="button" onClick={()=>{HISTORY.length=0;setItems([])}}>清除紀錄</button></div>{expanded&&<div style={{marginTop:12,maxHeight:300,overflow:'auto'}}>{items.map((x,i)=><details key={i} open={i===0}><summary>{x.time} · {x.status} · {x.message}</summary><pre style={{whiteSpace:'pre-wrap',overflowWrap:'anywhere',background:'#f5ece9',padding:10}}>{JSON.stringify(x,null,2)}</pre></details>)}</div>}<small>報告可能包含本機路徑，分享前請檢查私人資訊。</small></section>}

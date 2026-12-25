import {useEffect,useRef,useState,ReactNode} from 'react'
import {QueryClient,useQuery} from '@tanstack/react-query'
import {flexRender,getCoreRowModel,getPaginationRowModel,useReactTable} from '@tanstack/react-table'
import {X,ChevronLeft,ChevronRight} from 'lucide-react'
import i18n from 'i18next'
import {initReactI18next} from 'react-i18next'
i18n.use(initReactI18next).init({resources:{ja:{translation:{}},en:{translation:{}}},lng:globalThis.localStorage?.lang||'ja',fallbackLng:'ja'})
export const t=(ja:string,en:string)=>i18n.language==='en'?en:ja
export type Row=Record<string,any>
export type Me={id:string,username:string,roles:string[],permissions?:string[],provider?:string,groups:string[],csrf:string,prefs?:{dark:boolean,lang:string}}
export const query=new QueryClient({defaultOptions:{queries:{retry:false,gcTime:0}}})
export const refresh=()=>query.invalidateQueries()
export const date=(d:string|number)=>d?new Date(typeof d==='number'?d*1000:d).toLocaleString('sv-SE',{timeZone:'Asia/Tokyo'}):'—'
export const size=(n:number)=>n<1024?n+' B':n<1048576?(n/1024).toFixed(1)+' KB':(n/1048576).toFixed(1)+' MB'
export const list=(v:string)=>v.split(',').map(x=>x.trim()).filter(Boolean)
export const osList=['IOS','IOS-XE','IOS-XR','NX-OS','ASA','FortiOS','PAN-OS']
export const context=(os:string)=>({FortiOS:'VDOM','PAN-OS':'VSYS',ASA:'Context'} as Row)[os]||'VRF'
export function save(blob:Blob,name:string){
 const a=document.createElement('a');a.href=URL.createObjectURL(blob);a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),10000)
}
export async function api(path:string,body?:Row,method=body?'POST':'GET',blob=false){
 const headers:Record<string,string>={}
 if(method!=='GET'){
 headers['Content-Type']='application/json'
 headers['X-CSRF-Token']=query.getQueryData<Me>(['me'])?.csrf||''
 if(method==='POST'&&crypto.randomUUID)headers['Idempotency-Key']=crypto.randomUUID()
 }
 const r=await fetch('/api/v1/'+path,{method,headers,body:body?JSON.stringify(body):undefined,cache:'no-store'})
 if(!r.ok){
 const data=await r.json().catch(()=>({}))
 if(r.status===401&&path!=='auth/login'){query.removeQueries({predicate:q=>q.queryKey[0]!=='me'});window.dispatchEvent(new CustomEvent('signedout',{detail:'expired'}))}
 const reason:Row={401:t('認証に失敗しました','Authentication failed'),403:t('権限がありません','Permission denied'),404:t('対象がありません','Not found'),409:t('重複または競合','Conflict'),422:t('入力を確認してください','Invalid input'),503:t('サービス停止中','Service unavailable')}
 throw Error([reason[r.status]||r.status,data.code||data.detail?.code||typeof data.detail==='string'&&data.detail,data.request_id].filter(Boolean).join(' · '))
 }
 return blob?r.blob():r.status===204?{}:r.json()
}
export function useRows(path:string,enabled=true,poll=0){
 const q=useQuery<Row[]>({queryKey:['rows',path],enabled,refetchInterval:poll||false,queryFn:async()=>{
 const all:Row[]=[]
 for(let page=1;;page++){
 const data=await api(path+(path.includes('?')?'&':'?')+'page='+page+'&page_size=300')
 if(Array.isArray(data))return data
 all.push(...data.items)
 if(!data.items.length||all.length>=data.total||data.total==null)return all
 }
 }})
 return {rows:q.data||[],error:q.error,loading:q.isLoading}
}
export function Modal({title,close,children}:{title:string,close:()=>void,children:ReactNode}){
 const ref=useRef<HTMLDialogElement>(null)
 useEffect(()=>{ref.current?.showModal()},[])
 return <dialog ref={ref} onCancel={close}><div className="title"><h2>{title}</h2><button aria-label={t('閉じる','Close')} onClick={close}><X/></button></div>{children}</dialog>
}
export function Tag({v}:{v:string}){return <span className={'tag '+(['UP','SUCCESS','ACCEPTED','COMPLETED'].includes(v)?'':['DOWN','FAILED'].includes(v)?'bad':'warn')}>{v||'—'}</span>}
export function Grid({columns,rows}:{columns:ReactNode[],rows:ReactNode[][]}){
 const [pagination,set]=useState({pageIndex:0,pageSize:50})
 const table=useReactTable<ReactNode[]>({data:rows,columns:columns.map((header,i)=>({id:String(i),header:String(i),cell:ctx=>ctx.row.original[i]})),getCoreRowModel:getCoreRowModel(),getPaginationRowModel:getPaginationRowModel(),autoResetPageIndex:false,state:{pagination},onPaginationChange:set})
 useEffect(()=>{if(pagination.pageIndex>=table.getPageCount()&&pagination.pageIndex)table.setPageIndex(0)},[rows.length])
 return <><div className="scroll"><table><thead><tr>{columns.map((x,i)=><th key={i}>{x}</th>)}</tr></thead><tbody>{table.getRowModel().rows.map(r=><tr key={r.id}>{r.getVisibleCells().map(c=><td key={c.id}>{flexRender(c.column.columnDef.cell,c.getContext())}</td>)}</tr>)}</tbody></table>{!rows.length&&<p className="dim py-4">{t('該当するデータはありません','No matching records')}</p>}</div>{rows.length>50&&<div className="row wrap"><button disabled={!table.getCanPreviousPage()} onClick={()=>table.previousPage()}><ChevronLeft/></button>{pagination.pageIndex+1} / {table.getPageCount()}<button disabled={!table.getCanNextPage()} onClick={()=>table.nextPage()}><ChevronRight/></button></div>}</>
}
export function ErrorBox({error}:{error:Error|null}){return error?<div role="alert" className="err">{error.message}</div>:null}
export function useAction(){
 const [busy,set]=useState(false),[error,fail]=useState<Error|null>(null)
 async function run(fn:()=>Promise<void>){if(busy)return;fail(null);set(true);try{await fn()}catch(e){fail(e as Error)}finally{set(false);refresh()}}
 return {busy,run,problem:<ErrorBox error={error}/>}
}

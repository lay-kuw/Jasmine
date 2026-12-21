import {useState,useRef,lazy,Suspense} from 'react'
import {useVirtualizer} from '@tanstack/react-virtual'
import {t,api,useRows,Tag,Grid,ErrorBox,Modal,useAction,Row,save,size,date,list} from './core'
import {GroupPicker,recipients} from './groups'
const Split=lazy(()=>import('./split'))
async function waitForJob(path:string,data:Row){
 for(let n=0;n<180&&['PENDING','RUNNING','QUEUED','SAVING'].includes(data.status);n++){
 await new Promise(resolve=>setTimeout(resolve,1000))
 data=await api(path+'/'+data.id)
 }
 if(data.status!=='SUCCESS')throw Error(t('処理結果を取得できませんでした','Result unavailable')+' · '+data.status+' · '+(data.error||data.id))
 return data
}
async function archive(ids:string[]){
 const result=await waitForJob('archives',await api('archives',{artifact_ids:ids,async:true}))
 save(await api('archives/'+result.id+'/download',undefined,'GET',true),'logs.zip')
}
export function Reader({text}:{text:string}){
 const [q,set]=useState('')
 const ref=useRef<HTMLDivElement>(null)
 const lines=text.split('\n').filter(l=>l.includes(q))
 const v=useVirtualizer({count:lines.length,getScrollElement:()=>ref.current,estimateSize:()=>21,overscan:10})
 return <><input className="mb-3" placeholder={t('検索','Search')} value={q} onChange={e=>set(e.target.value)}/><div className="reader" ref={ref}><div style={{height:v.getTotalSize(),position:'relative'}}>{v.getVirtualItems().map(i=><div key={i.index} style={{position:'absolute',top:i.start,color:lines[i.index].startsWith('+')?'#87eac8':lines[i.index].startsWith('-')?'#ff92ab':''}}>{lines[i.index]}</div>)}</div></div></>
}
export function HistoryView({admin,edit,go,permissions}:{permissions:string[],admin:boolean,edit:boolean,go:(i:number)=>void}){
 const {rows,error}=useRows('captures',true,30000)
 const [groups,change]=useState<string[]>([]),[notice,inform]=useState('')
 const options=useRows('address-groups',edit)
 const [cc,setCc]=useState(''),[subject,setSubject]=useState('Jasmine Hub'),[body,setBody]=useState('')
 const [q,set]=useState(''),[ids,pick]=useState<string[]>([]),[log,open]=useState<Row|null>(null),[mail,toggle]=useState(false),[to,address]=useState('')
 const {run,busy,problem}=useAction()
 const selected=rows.filter(l=>ids.includes(l.id))
 const sensitive=selected.some(x=>x.sensitive)||selected.length!==ids.length
 const total=size(selected.reduce((a,l)=>a+l.size,0))
 const visible=rows.filter(r=>[r.name,date(r.created_at),r.job_id,r.commands,r.status].join(' ').toLowerCase().includes(q.toLowerCase()))
 const summary=selected.map(l=>l.name+' · '+size(l.size)+' · '+date(l.created_at)).join('\n')
 return <div className="card"><ErrorBox error={error}/>{problem}<input type="search" className="w-full" value={q} onChange={e=>set(e.target.value)} placeholder={t('機器・日時・ジョブ・コマンド・結果','Device, date, job, command, status')}/>
  {notice&&<p role="status" className="notice">{notice}</p>}
 {sensitive&&<p className="notice">{t('機密ログはメール不可です。ZIP 出力には専用の権限が必要です。','Sensitive logs cannot be mailed. ZIP export requires separate permission.')}</p>}
 <div className="row wrap"><b>{ids.length} · {total}</b>{edit&&<>
 <button disabled={!ids.length||busy||(sensitive&&!permissions.includes('export_sensitive'))} onClick={()=>run(()=>archive(ids))}>{busy?'…':'ZIP'}</button>
 <button disabled={!ids.length||busy||sensitive} onClick={()=>toggle(true)}>{t('メール','Mail')}</button>
 {admin&&<button disabled={!ids.length||busy} onClick={()=>{if(confirm(t('完全に削除しますか？ 参照中は削除待ちになります。','Delete permanently? Busy files will be queued.')+' '+ids.length+' · '+total+'\n'+summary))run(async()=>{let waiting=0;for(const id of ids){const r=await api('artifacts/'+id+'?defer=1',undefined,'DELETE');if(r.status==='PENDING')waiting++;pick(xs=>xs.filter(x=>x!==id))}inform(t('削除済み ','Deleted ')+(ids.length-waiting)+' · '+t('削除待ち ','Pending ')+waiting)})}}>{t('削除','Delete')}</button>}
 </>}</div>
 <Grid columns={[edit?<input type="checkbox" checked={!!visible.length&&visible.every(r=>ids.includes(r.id))} onChange={e=>pick(e.target.checked?visible.map(l=>l.id):[])}/>:null,t('機器','Device'),'JST','Job',t('結果','Status'),t('サイズ','Size'),t('コマンド','Commands')]} rows={visible.map(r=>[edit&&<input type="checkbox" checked={ids.includes(r.id)} onChange={e=>pick(e.target.checked?[...ids,r.id]:ids.filter(x=>x!==r.id))}/>,<button className="flat" onClick={()=>run(async()=>open({...r,...await api('artifacts/'+r.id)}))}>{r.name}{r.sensitive?' · '+t('機密','Sensitive'):''}{r.pending_delete?' · '+t('削除待ち','Deletion pending'):''}</button>,date(r.created_at),r.job_id?.slice(0,8),<Tag v={r.status}/>,size(r.size),r.commands?.join(', ')])}/>
 {log&&(!log.raw||permissions.includes('raw'))&&<Modal title={log.name+' · '+date(log.created_at)} close={()=>open(null)}><div className="row wrap"><b>{log.raw?t('原本を表示中','Original displayed'):t('マスク表示','Masked')}</b>
 {permissions.includes('raw')&&<button disabled={busy} onClick={()=>{if(log.raw||confirm(t('機密情報を含む可能性がある原本を表示しますか？','Reveal the original, which may contain secrets?')))run(async()=>open({...log,...await api('artifacts/'+log.id+(log.raw?'':'/raw')),raw:!log.raw}))}}>{log.raw?t('マスクに戻す','Mask'):t('原本を表示','Reveal original')}</button>}</div>
 <Reader key={String(!!log.raw)} text={log.text}/>{edit&&!log.raw&&<button onClick={()=>run(async()=>save(await api('artifacts/'+log.id+'/download',undefined,'GET',true),log.name+'.log'))}>{t('ダウンロード','Download')}</button>}{problem}</Modal>}
 {mail&&<Modal title={t('メール送信','Send email')} close={()=>toggle(false)}><pre>{summary}</pre><GroupPicker options={options} groups={groups} change={change}/><input type="email" className="w-full" multiple placeholder={t('宛先（カンマ区切り）','Recipients, comma-separated')} value={to} onChange={e=>address(e.target.value)}/><input type="email" multiple className="w-full" value={cc} onChange={e=>setCc(e.target.value)} placeholder="CC"/><input className="w-full" value={subject} placeholder={t('件名','Subject')} onChange={e=>setSubject(e.target.value)}/><textarea className="w-full" value={body} onChange={e=>setBody(e.target.value)} placeholder={t('本文','Message')}/>{problem}<button className="primary mt-3" disabled={(!list(to).length&&!groups.length)||busy} onClick={()=>{if(confirm([to,recipients(options.rows,groups),cc,subject,body,summary].join('\n')))run(async()=>{await api('mail-jobs',{artifact_ids:ids,recipients:list(to),address_group_ids:groups,cc:list(cc),subject,body,mode:''});go(7)})}}>{t('送信','Send')} · {total}</button></Modal>}</div>
}
export function MailView(){
 const {rows,error}=useRows('mail-jobs',true,10000)
 const {run,busy,problem}=useAction()
 return <div className="card"><ErrorBox error={error}/>{problem}
 <Grid columns={['JST',t('宛先','To'),t('添付','Files'),t('サイズ','Size'),t('状態','Status'),'']} rows={rows.map(r=>[date(r.created_at),r.recipients?.join(', '),r.diff_id?'jasmine-diff.txt':r.artifact_ids?.length,r.parts?.length?size(r.parts.reduce((n:number,m:Row)=>n+m.size,0)):r.size!=null?size(r.size):'—',<div><Tag v={r.status}/>{r.error&&<p>{r.error}</p>}{r.parts?.length>0&&<details><summary>{t('送信結果','Parts')}</summary>{r.parts.map((part:Row)=><p key={part.part}>#{part.part} · {size(part.size)} <Tag v={part.status}/></p>)}</details>}</div>,r.status==='NEEDS_ACTION'?['split','url','summary','cancel'].map((mode,i)=>r.diff_id&&i<2?null:<button disabled={busy} key={mode} onClick={()=>confirm(mode+' · '+r.recipients.join(', '))&&run(()=>api('mail-jobs/'+r.id+'/resolve',{mode}))}>{t(['分割','URL','概要のみ','キャンセル'][i],mode)}</button>):['UNKNOWN','FAILED','PARTIAL'].includes(r.status)&&<button disabled={busy} onClick={()=>confirm(t('重複の可能性があります。再送しますか？','Delivery may be duplicated. Retry?'))&&run(()=>api('mail-jobs/'+r.id+'/retry',{confirm_duplicate:true}))}>{t('再送','Retry')}</button>])}/></div>
}
function DiffMail({result,close,sent}:{result:Row,close:()=>void,sent:()=>void}){
 const [groups,change]=useState<string[]>([]),[to,address]=useState(''),[subject,set]=useState('Jasmine Hub · Diff'),[body,write]=useState('')
 const options=useRows('address-groups')
 const {run,problem,busy}=useAction()
 const attachment='jasmine-diff.txt · '+size(new Blob([result.text]).size)
 return <Modal title={t('差分をメール送信','Email comparison')} close={close}>
 <form className="fields" onSubmit={e=>{e.preventDefault()
 if(confirm([to,recipients(options.rows,groups),subject,body,attachment].join('\n')))run(async()=>{
 await api('mail-jobs',{diff_id:result.id,recipients:list(to),address_group_ids:groups,subject,body})
 sent()
 })
 }}>
 <b>{attachment}</b>
 <small>{result.sources.join(' / ')}</small>
 <GroupPicker groups={groups} change={change} options={options}/>
 <label>{t('宛先','To')}<input type="email" multiple value={to} onChange={e=>address(e.target.value)}/></label>
 <label>{t('件名','Subject')}<input value={subject} onChange={e=>set(e.target.value)}/></label>
 <label>{t('本文','Message')}<textarea value={body} onChange={e=>write(e.target.value)}/></label>
 {problem}<button className="primary" disabled={busy||(!groups.length&&!list(to).length)}>{t('送信','Send')}</button>
 </form></Modal>
}
export function Compare({edit,go}:{edit:boolean,go:(n:number)=>void}){
 const [mail,toggle]=useState(false)
 const {rows,error}=useRows('captures')
 const [result,show]=useState<Row|null>(null),[side,split]=useState(false),[files,upload]=useState(false)
 const {run,busy,problem}=useAction()
 return <div className="card"><ErrorBox error={error}/>{problem}<form onSubmit={e=>{
 e.preventDefault();const f=new FormData(e.currentTarget)
 run(async()=>{
 const ids=['A','B'].map(x=>String(f.get(x)))
 if(files&&['A','B'].some(k=>(f.get(k) as File).size>1048576))throw Error(t('各ファイルは1 MiBまでです','Each file must be at most 1 MiB'))
 const texts=files?await Promise.all(['A','B'].map(x=>(f.get(x) as File).text())):[]
 const command=String(f.get('command')||'')
 let data=await api('diffs',{async:!files,artifact_ids:files?[]:ids,files:texts,command,spaces:f.has('spaces'),timestamps:f.has('timestamps'),counters:f.has('counters'),exclude:String(f.get('exclude')||'')})
 if(!files&&data.id)data=await waitForJob('diffs',data)
 const sources=ids.map(id=>rows.find(row=>id===row.id))
 show({...data,ids,texts,sendable:!files&&data.id&&sources.every(r=>r&&!r.sensitive),sources:sources.map(row=>row?row.name+' · '+date(row.created_at):'')});split(false)
 })
 }}>
 <label><input type="checkbox" checked={files} onChange={()=>upload(!files)}/>{t('ファイルを比較','Compare local files')}</label>
 {['A','B'].map((k,i)=><label className="row wrap" key={k}>{k}{files?<input name={k} type="file" required/>:<select name={k} required defaultValue={rows[i]?.id} key={rows.length}>{rows.map(l=><option key={l.id} value={l.id}>{l.name} · {date(l.created_at)} · {l.id.slice(0,8)}</option>)}</select>}</label>)}
 <div className="row wrap">{!files&&<select name="command"><option value="">{t('全文','Full text')}</option>{[...new Set(rows.flatMap(r=>r.commands||[]))].map(v=><option key={v}>{v}</option>)}</select>}
 {['spaces','timestamps','counters'].map((k,i)=><label key={k}><input type="checkbox" name={k}/>{t(['空白を正規化','日時を無視','カウンタを無視'][i],k)}</label>)}<input name="exclude" placeholder={t('除外する正規表現','Exclude regex')}/>
 <button className="primary" disabled={busy}>{busy?t('処理中…','Working…'):t('比較','Compare')}</button></div></form>
 {result&&<><div className="row wrap"><span>{t('除外行','Excluded')} {result.counts?.join(' / ')}</span><button onClick={()=>run(async()=>{if(!side&&!result.texts.length){const texts=await Promise.all(result.ids.map(async(id:string)=>(await api('artifacts/'+id)).text));show({...result,texts})}split(!side)})}>{side?t('差分','Unified'):t('原文を並べる','Originals side by side')}</button>
 {edit&&['text','html'].map(k=><button key={k} onClick={()=>save(new Blob([result[k]],{type:'text/'+k}),'diff.'+(k==='text'?'txt':'html'))}>{k==='text'?'TXT':'HTML'}</button>)}</div>
 {edit&&result.sendable&&<div className="row wrap"><button disabled={busy} onClick={()=>toggle(true)}>{t('差分をメール送信','Email comparison')}</button>
 {mail&&<DiffMail result={result} close={()=>toggle(false)} sent={()=>go(7)}/>}</div>}
 {side?<Suspense fallback="…"><Split texts={result.texts}/></Suspense>:result.text?<Reader text={result.text}/>:t('差分なし','Identical')}</>}
 </div>
}

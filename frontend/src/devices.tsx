import {useState} from 'react'
import Papa from 'papaparse'
import {Grid,Row,useRows,api,useAction,ErrorBox,t,Tag,Modal,save,context,list,date} from './core'
import {Editor} from './admin'

import {GroupPicker,recipients} from './groups'
import {Reader} from './history'
const fields=['name','host','port','os','site','group','credential_id','jump_id','fingerprint','enabled','ping_enabled']
export function parseCSV(text:string){
 const {data,errors,meta}=Papa.parse<Record<string,string>>(text,{header:true,skipEmptyLines:'greedy'})
 if(errors.length||!data.length||!meta.fields?.includes('name')||!meta.fields.includes('host')||!meta.fields.includes('os')||meta.fields.some(k=>!fields.includes(k)))throw Error(t('CSV 列を確認してください','Check CSV columns'))
 return data.map(d=>({...d,port:Number(d.port||22),enabled:!['false','0'].includes(d.enabled),ping_enabled:!['false','0'].includes(d.ping_enabled)}))
}
type Go={go:(i:number)=>void}
function Events({d,close}:{d:Row,close:()=>void}){
 const {rows,error}=useRows('devices/'+d.id+'/events',true,30000)
 return <Modal title={d.name+' · '+t('監視履歴','Monitoring history')} close={close}>
 <p>{[d.host,d.os,d.model,d.version,d.serial].filter(Boolean).join(' · ')}</p>
 <small>{(d.tags||[]).join(', ')}</small><p>{d.notes}</p>
 <h3 className="mt-3">{t('最終 SSH 結果','Last SSH result')}</h3>
 <p>{date(d.last_ssh_at)} · <Tag v={d.last_ssh_status||'—'}/></p>
 <h3 className="mt-3">{t('Ping 状態変化','Ping transitions')}</h3><ErrorBox error={error}/>
 <Grid columns={['JST',t('状態','Status'),'RTT',t('損失率','Loss'),t('応答／送信','Received / sent'),t('観測地点','Origin')]} rows={rows.map(r=>[date(r.time),<Tag v={r.status}/>,r.rtt!=null?r.rtt+' ms':'—',r.loss!=null?r.loss+'%':'—',r.sent!=null?r.received+' / '+r.sent:'—',r.origin||'—'])}/>
 </Modal>
}
export function Devices({capture,admin,edit,go}:Go&{capture:boolean,admin:boolean,edit:boolean}){
 const {rows,error}=useRows('devices',true,30000)
 const [filter,f]=useState<Row>({}),[q,search]=useState(''),[ids,set]=useState<string[]>([])
 const [history,inspect]=useState('')
 const [group,setGroup]=useState('')
 const [plan,show]=useState(false),[device,pick]=useState<Row|null>(null),[note,msg]=useState('')
 const {run,problem,busy}=useAction()
 const visible=rows.filter(d=>(d.name+' '+d.host).toLowerCase().includes(q.toLowerCase())&&Object.entries(filter).every(([k,v])=>!v||d[k]===v))
 const targets=rows.filter(d=>d.enabled&&ids.includes(d.id))
 const adjust=(arr:string[],on:boolean)=>set(on?[...new Set([...ids,...arr])]:ids.filter(x=>!arr.includes(x)))
 const selected=visible.filter(d=>d.enabled).map(d=>d.id)
 return <><div className="card"><ErrorBox error={error}/>{problem}
 <div className="row wrap"><input type="search" placeholder={t('名前・IP','Name or IP')} value={q} onChange={e=>search(e.target.value)}/>{['os','site','group','status'].map((k,i)=><select key={k} value={filter[k]||''} onChange={e=>f({...filter,[k]:e.target.value})}><option value="">{t(['OS','拠点','グループ','状態'][i],k.toUpperCase())}</option>{[...new Set(rows.map(d=>d[k]))].filter(Boolean).map(v=><option key={v}>{v}</option>)}</select>)}</div>
 <div className="row wrap"><b>{targets.length}{t(' 件選択',' selected')}</b><button className="flat" onClick={()=>set([])}>{t('解除','Clear')}</button>
 {admin&&!capture&&<><button onClick={()=>pick({})}>＋ {t('登録','Register')}</button>
 <button onClick={()=>save(new Blob([Papa.unparse({fields,data:rows.map(d=>fields.map(k=>d[k]))},{escapeFormulae:true})]),'devices.csv')}>CSV ↓</button>
 <label>CSV ↑<input type="file" accept=".csv" onChange={e=>{const file=e.target.files?.[0];e.target.value='';if(file)run(async()=>{
 const rows=parseCSV(await file.text())
 const {total}=await api('devices/import',{rows,preview:true})
 if(confirm(t('登録しますか？','Import?')+' '+total+'\n'+rows.map(d=>d['name' as keyof typeof d]+' · '+d['host' as keyof typeof d]).join('\n')))await api('devices/import',{rows,preview:false})
 })}}/></label></>}
 {edit&&!capture&&['ping','test'].map(k=><button disabled={busy||!targets.length} key={k} onClick={()=>run(async()=>{
 msg('');const results=[]
 for(const d of targets){
 try{const r=await api('devices/'+d.id+'/'+k,{});results.push(d.name+' · '+(r.status||r.result||r.id||'OK'))}
 catch(e){results.push(d.name+' · '+(e as Error).message)}
 msg(results.length+' / '+targets.length)
 }
 msg(results.join(' / '))
 })}>{k==='ping'?'Ping':'SSH'}</button>)}
 {edit&&capture&&<><select aria-label={t('定期取得グループ','Schedule group')} value={group} onChange={e=>setGroup(e.target.value)}><option value="">{t('選択した機器を対象','Selected devices')}</option>{[...new Set(rows.filter(r=>r.enabled).map(d=>d.group))].map(g=><option key={g} value={g}>{t('定期取得グループ','Schedule group')} · {g}</option>)}</select></>}
 {edit&&<button className="primary" disabled={!targets.length&&!group} onClick={()=>show(true)}>{t('取得設定','Configure capture')}</button>}</div>
 {note&&<p className="notice">{note}</p>}
 <Grid columns={[<input type="checkbox" checked={!!selected.length&&selected.every(id=>ids.includes(id))} onChange={e=>adjust(selected,e.target.checked)}/>,t('機器','Device'),'IP','OS',t('拠点','Site'),t('グループ','Group'),'Ping','RTT',t('最終 SSH','Last SSH'),'']} rows={visible.map(d=>[<input type="checkbox" disabled={!d.enabled} checked={ids.includes(d.id)} onChange={e=>adjust([d.id],e.target.checked)}/>,<button className="flat" onClick={()=>inspect(d.id)}>{d.name}</button>,d.host,<>{d.os}{d.legacy_ssh&&<> <span className={'tag '+(d.legacy_ssh_active?'warn':'bad')} title={d.legacy_ssh.reason+' · '+d.legacy_ssh.approver+' · '+date(d.legacy_ssh.expires)}>{d.legacy_ssh_active?t('旧式SSH','Legacy SSH'):t('旧式SSH 期限切れ','Legacy SSH expired')}</span></>}</>,d.site,d.group,<Tag v={d.enabled===false?'OFF':d.status}/>,d.rtt!=null?d.rtt+' ms':'—',<button className="flat" onClick={()=>inspect(d.id)}>{d.last_ssh_status||t('監視履歴','History')} {d.last_ssh_at?date(d.last_ssh_at):''}</button>,admin&&!capture&&<button onClick={()=>pick(d)}>{t('編集','Edit')}</button>])}/>
 </div>
 {history&&rows.filter(r=>r.id===history).map(d=><Events key={d.id} d={d} close={()=>inspect('')}/>)}
 {device&&<Modal title={device.name||t('登録','Add')} close={()=>pick(null)}><Editor path="devices" row={device} close={()=>pick(null)}/></Modal>}
 {plan&&<Plan group={group} targets={group?rows.filter(r=>r.enabled&&r.group===group):targets} close={()=>show(false)} go={go}/>}
 {capture&&<Jobs/>}</>
}
// Catalogue order of technology categories; anything unknown (older rows) goes last.
const ORDER=['system','hardware','interfaces','l2','routing','bgp','ospf','eigrp','isis','bfd','redundancy','multicast','mpls','vpn','security','services','logs','support']
export function categories(rows:Row[]):[string,Row[]][]{
 const groups=new Map<string,Row[]>()
 for(const c of rows){const k=c.category||'other';groups.set(k,[...(groups.get(k)||[]),c])}
 const rank=(k:string)=>ORDER.includes(k)?ORDER.indexOf(k):ORDER.length
 return [...groups.entries()].sort((a,b)=>rank(a[0])-rank(b[0]))
}
function Plan({targets,close,go,group}:Go&{targets:Row[],close:()=>void,group:string}){
 const commands=useRows('commands'),profiles=useRows('command-profiles')
 const [notify,to]=useState(''),[mode,selectMode]=useState(''),[when,selectWhen]=useState('always')
 const [cron,setCron]=useState(''),[timezone,zone]=useState('Asia/Tokyo')
 const options=useRows('address-groups')
 const [groups,change]=useState<string[]>([])
 const [cmd,set]=useState<string[]>([]),[scopes,scope]=useState<Row>({}),[interval,period]=useState(3600)
 const {run,problem,busy}=useAction()
 const available=commands.rows.filter(c=>c.approved&&targets.some(d=>d.os===c.os))
 const latest=available.filter(c=>!available.some(x=>x.os===c.os&&x.code===c.code&&x.version>c.version))
 const chosen=cmd.flatMap(id=>available.filter(c=>c.id===id))
 const contexts=Object.fromEntries(targets.map(d=>[d.id,list(scopes[d.id]||'')]))
 const plan=targets.map(d=>chosen.filter(c=>c.os===d.os).map(c=>c.command))
 function submit(schedule:boolean){
 for(const d of targets){
 const scoped=contexts[d.id]
 if(scoped.some((name:string)=>!d.contexts?.includes(name)))return alert(d.name+' · '+t('登録したコンテキストを指定してください','Choose a registered context'))
 if(scoped.length&&!chosen.some(c=>c.os===d.os&&c.contextual))return alert(d.name+' · '+t('コンテキストに対応したコマンド（'+context(d.os)+' 印）を選択してください','Select at least one command marked '+context(d.os)))
 }
 const names=targets.map((d,i)=>d.name+' '+contexts[d.id].join(', ')+'\n'+plan[i].join(' · ')).join('\n')
 if(confirm((group?t('実行時のグループ全機器','All devices in group at runtime')+' · '+group+'\n':'')+targets.length+t(' 台',' hosts')+(schedule?' / '+(cron||interval+' s'):'')+'\n'+names+'\n'+notify+' '+recipients(options.rows,groups)+' '+(notify||groups.length?when+' '+mode:'')))run(async()=>{
 await api(schedule?'schedules':'jobs',{device_ids:group?[]:targets.map(d=>d.id),...(group?{device_groups:[group]}:{}),include_command_version_ids:chosen.map(c=>c.id),contexts:group?{}:contexts,...(list(notify).length||groups.length?{notification:{recipients:list(notify),address_group_ids:groups,mode,when}}:{}),...(schedule?(cron?{cron,timezone}:{interval}):{})})
 close();go(schedule?6:2)
 })
 }
 return <Modal title={t('取得設定','Capture plan')} close={close}><ErrorBox error={commands.error||profiles.error}/>{problem}
 {group&&<p className="notice">{group} · {t('実行時点でグループ内の有効機器すべてを対象にします。コンテキストは既定です。','All enabled group devices at runtime. Default context only.')}</p>}
 {!group&&<small>{t('全コマンドを既定のコンテキストで実行し、印の付いたコマンドは選択したコンテキストごとにも実行します。FortiOS（VDOM 有効）と ASA（マルチコンテキスト）では、印付きコマンドを選択した（未選択なら登録済みの全）コンテキストで実行します。','Every command runs in the default context; marked commands also run in each selected context. On FortiOS with VDOMs and multi-context ASA, marked commands run in the selected contexts, or in all registered ones when none is selected.')}</small>}
 {targets.map(d=><label className="scope" key={d.id}>{d.name} · {context(d.os)}<span>{!group&&d.contexts?.length?d.contexts.map((x:string)=><label key={x}><input type="checkbox" checked={contexts[d.id].includes(x)} onChange={e=>scope({...scopes,[d.id]:(e.target.checked?[...contexts[d.id],x]:contexts[d.id].filter((v:string)=>v!==x)).join(',')})}/>{x}</label>):t('既定','Default')}</span></label>)}
 <hr/><div className="row wrap">{['Basic','Full Status',...profiles.rows.map(p=>p.name)].map((n,i)=><button key={i} onClick={()=>set(i>1?profiles.rows[i-2].command_ids:latest.filter(c=>i===0?c.code==='version':!c.sensitive).map(c=>c.id))}>{n}</button>)}</div>
 {categories(available).map(([key,rows])=>{
 const newest=rows.filter(c=>latest.includes(c)),all=newest.every(c=>cmd.includes(c.id))
 return <details key={key} className="item command-group"><summary>{t(rows[0].category_ja||key,rows[0].category_en||key)} <small>{rows.filter(c=>cmd.includes(c.id)).length}/{newest.length}</small></summary>
 <button type="button" onClick={()=>set(all?cmd.filter(id=>!newest.some(c=>c.id===id)):[...cmd.filter(id=>!rows.some(c=>c.id===id)),...newest.map(c=>c.id)])}>{all?t('この分類を解除','Clear category'):t('この分類をすべて選択','Select category')}</button>
 {rows.map(c=><label key={c.id} className="row"><input type="checkbox" checked={cmd.includes(c.id)} onChange={e=>set(e.target.checked?[...cmd.filter(id=>!available.some(x=>x.id===id&&x.code===c.code&&x.os===c.os)),c.id]:cmd.filter(x=>x!==c.id))}/>{c.os} · {t(c.title_ja||c.code,c.title_en||c.code)} <code>{c.command}</code> <small>v{c.version}</small>{c.contextual&&<span className="tag">{context(c.os)}</span>}</label>)}
 </details>})}
 {plan.some(p=>!p.length)&&<div className="notice">{t('各 OS でコマンドを選択してください','Select commands for every platform')}</div>}
 <GroupPicker options={options} groups={groups} change={change}/><div className="row wrap"><input type="email" multiple value={notify} placeholder={t('通知先（任意）','Notify (optional)')} onChange={e=>to(e.target.value)}/>{(notify||groups.length>0)&&<><select value={when} onChange={e=>selectWhen(e.target.value)}>{['always','success','failure'].map((v,i)=><option key={v} value={v}>{t(['常に','成功時','失敗時'][i],v)}</option>)}</select><select value={mode} onChange={e=>selectMode(e.target.value)}>{['','split','url','summary','cancel'].map((v,i)=><option key={v} value={v}>{t(['超過時に確認','分割','URL','概要のみ','キャンセル'][i],v||'Ask if oversized')}</option>)}</select></>}</div>
 <div className="row wrap dialog-actions">{!group&&<button className="primary" disabled={busy||!plan.length||plan.some(p=>!p.length)} onClick={()=>submit(false)}>{t('今すぐ取得','Run now')}</button>}
 <select value={cron&&['0 9 * * *','0 9 * * 1','0 9 1 * *'].includes(cron)?cron:cron?'custom':''} onChange={e=>setCron(e.target.value==='custom'?'30 9 * * *':e.target.value)}>
 {['','0 9 * * *','0 9 * * 1','0 9 1 * *','custom'].map((c,i)=><option key={c} value={c}>{t(['間隔指定','毎日 9時','毎週月曜 9時','毎月1日 9時','Cron 指定'][i],['Interval','Daily 09:00','Mondays 09:00','First day 09:00','Custom Cron'][i])}</option>)}</select>
 {cron&&<select aria-label={t('タイムゾーン','Timezone')} value={timezone} onChange={e=>zone(e.target.value)}>{[...new Set(['Asia/Tokyo','UTC',...(Intl.supportedValuesOf?.('timeZone')||[])])].map(z=><option key={z}>{z}</option>)}</select>}
 <input placeholder="Cron"  value={cron} onChange={e=>setCron(e.target.value)}/><input disabled={!!cron} type="number" min={60} value={interval} onChange={e=>period(+e.target.value)}/>{t('秒','s')}<button disabled={busy||!plan.length||(!cron&&interval<60)||plan.some(p=>!p.length)} onClick={()=>submit(true)}>{t('定期取得','Schedule')}</button></div></Modal>
}
function Jobs(){
 const {rows,error}=useRows('jobs',true,5000)
 const [selected,details]=useState(''),[log,show]=useState('')
 const devices=useRows('devices',!!selected)
 const job=rows.find(j=>j.id===selected)
 const {busy,run,problem}=useAction()
 return <div className="card"><h2>{t('ジョブ','Jobs')}</h2><ErrorBox error={error}/>{problem}<Grid columns={['JST','ID',t('状態','Status'),t('進捗','Progress'),'']} rows={rows.map(j=>[date(j.created_at||j.created),<button className="flat" onClick={()=>details(j.id)}>{j.id.slice(0,8)}</button>,<Tag v={j.status}/>,(j.done??j.progress??'—')+' / '+(j.device_ids?.length||'—'),['RUNNING','QUEUED','PENDING'].includes(j.status)?<button disabled={busy} onClick={()=>run(()=>api('jobs/'+j.id+'/cancel',{}))}>{t('中止','Cancel')}</button>:['FAILED','PARTIAL','CANCELLED','INTERRUPTED'].includes(j.status)&&<button disabled={busy} onClick={()=>run(()=>api('jobs/'+j.id+'/retry',{}))}>{t('再実行','Retry')}</button>])}/>
 {job&&<Modal title={t('ジョブ詳細','Job details')+' · '+job.id.slice(0,8)} close={()=>{details('');show('')}}>
 <div className="detail-code">{job.id}</div><p>{date(job.created_at)} JST · {job.done}/{job.total} <Tag v={job.status}/></p>
 <p>{job.commands?.map((c:Row)=>c.os+' · '+c.command+' v'+c.version).join(', ')}</p>
 {problem}<ErrorBox error={devices.error}/><Grid columns={[t('機器','Device'),t('状態','Status'),t('結果','Result')]} rows={job.device_ids.map((id:string)=>{
 const r=job.results?.find((x:Row)=>x.device_id===id)
 return [devices.rows.find(d=>d.id===id)?.name||id,<Tag v={r?.status||'PENDING'}/>,<>{r?.error}{r?.artifact_id&&<button disabled={busy} onClick={()=>run(async()=>show((await api('artifacts/'+r.artifact_id)).text))}>{t('ログを開く','View log')}</button>}</>]
 })}/>{log&&<Reader text={log}/>}</Modal>}</div>
}
export function Schedule({go}:Go){
 const plans=useRows('schedules',true,15000),devices=useRows('devices'),commands=useRows('commands')
 const {busy,run,problem}=useAction()
 return <><div className="card"><button className="primary" onClick={()=>go(2)}>＋ {t('対象選択','Select targets')}</button><ErrorBox error={plans.error||devices.error||commands.error}/>{problem}
 {plans.rows.map(r=><div key={r.id} className="item row between wrap"><div><b>{r.device_groups?.join(', ')} {devices.rows.filter(d=>(r.device_ids||[]).includes(d.id)).map(d=>d.name+' '+(r.contexts?.[d.id]||[]).join('/')).join(', ')}</b><br/>{commands.rows.filter(c=>r.include_command_version_ids.includes(c.id)).map(c=>c.command).join(' · ')}<br/><small>{r.notification?.recipients?.join(', ')} {r.cron?r.cron+' '+r.timezone:r.interval+' s'} · {r.enabled?date(r.next_run||r.due)+' JST':'OFF'}</small></div><button disabled={busy} onClick={()=>run(()=>api('schedules/'+r.id,{enabled:!r.enabled},'PATCH'))}>{r.enabled?t('一時停止','Pause'):t('再開','Resume')}</button><button disabled={busy} onClick={()=>confirm(t('この定期取得を削除しますか？','Delete this schedule?'))&&run(()=>api('schedules/'+r.id,undefined,'DELETE'))}>{t('削除','Delete')}</button></div>)}</div><Jobs/></>
}

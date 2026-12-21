import {useState,useRef,useEffect} from 'react'
import {Reader} from './history'
import {api,useRows,Row,ErrorBox,Tag,t,useAction,Modal,date} from './core'
type Stream={id:string,name:string,device_id:string,save:boolean,shared?:boolean,monitor_mode?:string}
function Panel({stream,query,stop,share}:{stream:Stream,query:string,stop:()=>void,share:()=>void}){
 const [paused,pause]=useState(false),[content,display]=useState(''),[state,status]=useState('CONNECTING'),[epoch,connect]=useState(0)
 const buffer=useRef(''),seq=useRef(0),gap=useRef(false),el=useRef<HTMLPreElement>(null)
 useEffect(()=>{
 const ws=new WebSocket((location.protocol==='https:'?'wss://':'ws://')+location.host+'/ws/terminal/'+stream.id+'?after='+seq.current)
 ws.onopen=()=>status('CONNECTED')
 ws.onmessage=e=>{
 const msg=JSON.parse(e.data)
 if(msg.seq&&msg.seq<=seq.current)return
 if(msg.seq&&msg.seq!==seq.current+1)gap.current=true
 seq.current=msg.seq||seq.current
 if(msg.status)status(msg.status)
 if(msg.text)buffer.current=(buffer.current+String(msg.text).replace(/\x1b\[[0-9;?]*[A-Za-z]|[\x00-\x08\x0b-\x1f\x7f]/g,'')+'\n').slice(-2000000).split('\n').slice(-10001).join('\n')
 }
 ws.onclose=()=>status(x=>['FAILED','STOPPED','UNSUPPORTED','PARTIAL','SUCCESS','INTERRUPTED'].includes(x)?x:'DISCONNECTED')
 return()=>{ws.onclose=null;ws.close()}
 },[epoch,stream.id])
 useEffect(()=>{if(!paused){const id=setInterval(()=>display(buffer.current),400);return()=>clearInterval(id)}},[paused])
 useEffect(()=>{if(el.current)el.current.scrollTop=el.current.scrollHeight},[content])
 return <div className="card"><h2>{stream.name}</h2><div className="row wrap"><Tag v={state}/><small>{stream.monitor_mode}</small>{stream.shared&&<small>{t('共有中','Shared')}</small>}<small>{stream.save?t('保存あり','Saving'):t('保存なし','Not saved')}</small>{gap.current&&<Tag v="GAP"/>}</div>
 {stream.monitor_mode==='POLLING'&&<p className="notice">{t('定期ポーリングのため、ログの重複や欠落が発生する可能性があります。','Polling may miss or repeat messages.')}</p>}
 <pre ref={el}>{content.split('\n').filter(l=>l.includes(query)).join('\n')}</pre>
 <div className="row wrap"><button onClick={()=>pause(!paused)}>{paused?t('再開','Resume'):t('表示停止','Pause')}</button><button onClick={()=>{buffer.current='';display('')}}>{t('クリア','Clear')}</button>
 {state==='DISCONNECTED'&&<button onClick={()=>connect(epoch+1)}>{t('再接続','Reconnect')}</button>}
 {!stream.shared&&<button onClick={share}>{t('共有','Share')}</button>}
 <button onClick={stop}>{stream.shared?t('閉じる','Close'):t('停止','Stop')}</button></div></div>
}
function Share({id,viewers,close}:{id:string,viewers:string[],close:()=>void}){
 const options=useRows('terminal-viewers')
 const [ids,set]=useState<string[]>(viewers)
 const {run,busy,problem}=useAction()
 return <Modal title={t('Termon の共有','Share Termon')} close={close}>
 <p>{t('機器の利用権限を持つ人を選択してください。全員の選択を外すと共有を終了します。','Choose authorized viewers. Deselect everyone to end sharing.')}</p>
 <ErrorBox error={options.error}/>{problem}
 {options.rows.map(u=><label key={u.id} className="item"><input type="checkbox" checked={ids.includes(u.id)} onChange={e=>set(e.target.checked?[...ids,u.id]:ids.filter(v=>v!==u.id))}/>{u.username}</label>)}
 {options.rows.length===0&&!options.loading&&<p>{t('候補がありません','No available viewers')}</p>}
 <button className="primary mt-3" disabled={busy||options.loading||ids.length>20} onClick={()=>run(async()=>{await api('terminal-sessions/'+id+'/share',{user_ids:ids});close()})}>{t('保存','Save')} · {ids.length}/20</button>
 </Modal>
}
export function Termon({go}:{go:(n:number)=>void}){
 const {rows,error}=useRows('devices')
 const sessions=useRows('terminal-sessions',true,5000)
 const [share,invite]=useState<Row|null>(null),[log,read]=useState<Row|null>(null)
 const [selected,set]=useState<string[]>([]),[streams,change]=useState<Stream[]>([]),[save,toggle]=useState(false),[query,search]=useState('')
 const {busy,run,problem}=useAction()
 function stop(items:Stream[]){run(async()=>{
 for(const s of items){if(!s.shared)await api('terminal-sessions/'+s.id+'/stop',{});change(prev=>prev.filter(x=>s.id!==x.id))}
 })}
 function start(){run(async()=>{
 for(const d of rows.filter(d=>selected.includes(d.id))){
 const r=await api('terminal-sessions',{device_id:d.id,save})
 change(xs=>[...xs,{id:r.id,name:d.name,device_id:d.id,save,monitor_mode:r.monitor_mode}])
 set(xs=>xs.filter(x=>x!==d.id))
 }
 })}
 return <><div className="card"><ErrorBox error={error}/>{problem}
 <div className="row wrap"><b>{selected.length+streams.length} / 20</b><label><input type="checkbox" checked={save} onChange={()=>toggle(!save)}/>{t('新規セッションを保存','Save new sessions')}</label>
 <button className="primary" onClick={start} disabled={!selected.length||busy||selected.length+streams.length>20}>{t('監視開始','Start')}</button>
 <button disabled={!streams.some(s=>!s.shared)||busy} onClick={()=>stop(streams.filter(s=>!s.shared))}>{t('すべて停止','Stop all')}</button>
 <button onClick={()=>go(3)}>{t('保存履歴','History')}</button></div>
 <small>{t('直近1万行まで表示。最後の閲覧者が切断して60秒後に監視を停止します。','Up to 10,000 lines. Stops 60 seconds after the last viewer disconnects.')}</small>
 {rows.some(d=>d.monitor_mode==='POLLING'&&selected.includes(d.id))&&<p className="notice">{t('ポーリングでは重複や欠落が発生する可能性があります。','Polling may miss or repeat messages.')}</p>}
 {share&&<Share id={share.id} viewers={share.viewers||[]} close={()=>invite(null)}/>}
 {log&&<Modal title={log.title} close={()=>read(null)}><Reader text={log.text}/></Modal>}
 {sessions.rows.some(r=>r.artifact_id)&&<details className="item"><summary>{t('最近保存したログ','Recent saved logs')}</summary>{sessions.rows.filter(r=>r.artifact_id).slice(0,10).map(r=>{
 const title=(rows.find(d=>d.id===r.device_id)?.name||r.device_id)+' · '+date(r.created_at)
 return <button key={r.id} className="flat" onClick={()=>run(async()=>read({title,...await api('artifacts/'+r.artifact_id)}))}>{title}</button>
 })}</details>}
 <ErrorBox error={sessions.error}/>
 {sessions.rows.filter(r=>r.status==='RUNNING'&&!streams.some(x=>x.id===r.id)).map(r=>{
 const name=rows.find(d=>d.id===r.device_id)?.name||r.device_id
 return <button key={r.id} onClick={()=>change(xs=>[...xs,{id:r.id,name,save:r.save,device_id:r.device_id,shared:r.shared,monitor_mode:r.monitor_mode}])}>{r.shared?t('共有を開く','Open shared'):t('再接続','Reconnect')} · {name}</button>
 })}
 {rows.every(d=>!d.enabled)&&<p className="notice">{t('有効な機器がありません。デバイスで登録してください。','Register an enabled device to begin monitoring.')}</p>}
 <div className="hosts mt-3">{rows.filter(d=>d.enabled&&!sessions.rows.some(r=>r.status==='RUNNING'&&r.device_id===d.id)&&!streams.some(s=>s.device_id===d.id)).map((d:Row)=><label key={d.id}><input disabled={busy||!['STREAM','POLLING'].includes(d.monitor_mode)} type="checkbox" checked={selected.includes(d.id)} onChange={e=>set(e.target.checked?[...selected,d.id]:selected.filter(id=>id!==d.id))}/><span>{d.name}<br/><small>{d.host} · {d.os} · {d.monitor_mode}</small></span></label>)}</div></div>
 {streams.length>0&&<input placeholder={t('全ホストを絞り込み','Filter all streams')} value={query} onChange={e=>search(e.target.value)}/>}
 <div className="streams">{streams.map(s=><Panel stream={s} query={query} key={s.id} stop={()=>stop([s])} share={()=>run(async()=>invite(await api('terminal-sessions/'+s.id)))}/>)}</div></>
}

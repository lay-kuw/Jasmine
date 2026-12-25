import {useState} from 'react'
import {useQuery} from '@tanstack/react-query'
import {t,api,useRows,Grid,Modal,ErrorBox,useAction,osList,Row,list,date,size,query,Me} from './core'

const fields:Record<string,string>={
 devices:'name host port os model serial version site group tags notes credential_id jump_id fingerprint ping_enabled ping_via_jump monitor_polling contexts enabled',
 credentials:'name username password private_key passphrase',
 'jump-servers':'name host port credential_id fingerprint',
 'device-groups':'name',
 'address-groups':'name addresses',
 'command-profiles':'name command_ids',
 'settings/ldap':'enabled host secondary port tls bind_dn password base_dn attribute mappings',
 'settings/smtp':'host port tls username password sender allowed max_bytes'
}
// Must match backend/drivers/legacy.py SUPPORTED. ssh-dss is not available in the SSH library.
export const legacyAlgorithms=['diffie-hellman-group14-sha1','diffie-hellman-group-exchange-sha1','diffie-hellman-group1-sha1','ssh-rsa','aes128-cbc','aes192-cbc','aes256-cbc','3des-cbc','hmac-sha1','hmac-sha1-96','hmac-md5','hmac-md5-96']
const day=(ts?:number)=>ts?new Date(ts*1000).toLocaleDateString('sv-SE',{timeZone:'Asia/Tokyo'}):''
function legacyPayload(form:FormData,current?:Row){
 if(!form.get('legacy_on'))return current?null:undefined
 const value={algorithms:legacyAlgorithms.filter(a=>form.getAll('legacy_algorithms').includes(a)),reason:String(form.get('legacy_reason')||'').trim(),approver:String(form.get('legacy_approver')||'').trim(),expires:new Date(form.get('legacy_expires')+'T23:59:59+09:00').getTime()/1000}
 const same=current&&value.algorithms.join()===current.algorithms.join()&&value.reason===current.reason&&value.approver===current.approver&&form.get('legacy_expires')===day(current.expires)
 return same?undefined:value
}
function LegacySSH({row}:{row:Row}){
 const current=row.legacy_ssh,[on,set]=useState(!!current)
 return <fieldset className="card"><legend>{t('旧式 SSH 例外（この機器のみ）','Legacy SSH exception (this device only)')}</legend>
 <label className="row"><input type="checkbox" name="legacy_on" checked={on} onChange={e=>set(e.target.checked)}/>{t('旧式アルゴリズムを許可する','Allow legacy algorithms')}</label>
 {current&&row.legacy_ssh_active===false&&<p role="alert" className="err">{t('例外の期限が切れています。この機器への接続は拒否されます。','This exception has expired. Connections to the device are refused.')}</p>}
 {on&&<><p className="notice">{t('SHA-1 鍵交換や CBC 暗号は安全性が低い方式です。互換性試験で必要と確認したものだけを選択し、期限を設けてください。踏み台や他の機器には適用されません。','SHA-1 key exchange and CBC ciphers are weak. Select only what compatibility testing requires and set an expiry. Jump hosts and other devices are not affected.')}</p>
 <div className="row wrap">{legacyAlgorithms.map(a=><label className="row" key={a}><input type="checkbox" name="legacy_algorithms" value={a} defaultChecked={current?.algorithms?.includes(a)}/><code>{a}</code></label>)}</div>
 <div className="grid-form"><label>{t('理由','Reason')}<input name="legacy_reason" required maxLength={200} defaultValue={current?.reason||''}/></label>
 <label>{t('承認者','Approver')}<input name="legacy_approver" required maxLength={100} defaultValue={current?.approver||''}/></label>
 <label>{t('期限（JST、当日末まで有効）','Expires (JST, end of day)')}<input name="legacy_expires" type="date" required defaultValue={day(current?.expires)}/></label></div></>}
 </fieldset>
}
const names:Record<string,string>={
 model:'型番',serial:'シリアル番号',version:'OS バージョン',tags:'タグ（カンマ区切り）',notes:'備考',monitor_polling:'実機確認済みのログ追尾を許可（欠落・重複の可能性あり）',addresses:'メールアドレス（カンマ区切り）',secondary:'副サーバー（任意）',contexts:'VRF・VDOM・VSYS・Context（カンマ区切り）',ping_via_jump:'踏み台経由 Ping',name:'名前',host:'ホスト',port:'ポート',os:'OS',site:'拠点',group:'グループ',credential_id:'認証情報',jump_id:'踏み台',fingerprint:'鍵指紋 (SHA256)',ping_enabled:'Ping 監視',enabled:'有効',username:'ユーザー名',password:'パスワード',private_key:'SSH 秘密鍵',passphrase:'パスフレーズ',command_ids:'コマンド',tls:'TLS',bind_dn:'Bind DN',base_dn:'Base DN',attribute:'検索属性',mappings:'グループ割り当て (JSON)',sender:'送信元',allowed:'許可する宛先・ドメイン',max_bytes:'最大サイズ (bytes)'
}
export function Editor({path,row={},close}:{path:string,row?:Row,close:()=>void}){
 const creds=useRows('credentials',fields[path].includes('credential_id')),jump=useRows('jump-servers',path==='devices'),groups=useRows('device-groups',path==='devices'),commands=useRows('commands',path==='command-profiles')
 const {run,problem,busy}=useAction()
 const [scopes,setScopes]=useState<string[]>(row.contexts||[])
 const [platform,setPlatform]=useState(row.os||osList[0])
 const scoped=['ASA','FortiOS','PAN-OS'].includes(platform)
 const settings=path.startsWith('settings/')
 const defaults:Row={port:path==='settings/smtp'?587:path==='settings/ldap'?636:22,max_bytes:20000000,attribute:'uid',enabled:true,ping_enabled:true,group:'default'}
 const options:Row={os:osList,tls:path==='settings/smtp'?['starttls','implicit']:['ldaps','starttls'],group:groups.rows.map(r=>r.name),credential_id:creds.rows,jump_id:jump.rows}
 return <form className="fields" onSubmit={e=>{e.preventDefault();const form=new FormData(e.currentTarget);run(async()=>{
 const payload:Row={}
 for(const key of fields[path].split(' ')){
 const value=String(form.get(key)??'')
 if(key==='command_ids')payload[key]=form.getAll(key)
 else if(key==='mappings')payload[key]=JSON.parse(value||'[]')
 else if(key==='contexts'){
 payload.contexts=list(value)
 payload.context_credentials=scoped?Object.fromEntries(payload.contexts.map((x:string)=>[x,form.get('credential:'+x)]).filter(([,v]:[string,FormDataEntryValue|null])=>v)):{}
 }
 else if(key==='allowed'||key==='addresses'||key==='tags')payload[key]=list(value)
 else if(key==='enabled'||key==='ping_enabled'||key==='ping_via_jump'||key==='monitor_polling')payload[key]=!!value
 else if(key==='port'||key==='max_bytes')payload[key]=Number(value)
 else if(['password','private_key','passphrase'].includes(key)&&!value)continue
 else payload[key]=value
 }
 if(path==='devices'){const legacy=legacyPayload(form,row.legacy_ssh);if(legacy!==undefined)payload.legacy_ssh=legacy}
 await api(path+(row.id&&!settings?'/'+row.id:''),payload,settings?'PUT':row.id?'PATCH':'POST')
 close()
 })}}>
 <ErrorBox error={creds.error||groups.error||jump.error||commands.error}/>
 <div className="grid-form">{fields[path].split(' ').map(key=>{
 if(key==='monitor_polling'&&['IOS','IOS-XE'].includes(platform))return null
 const val=row[key]??defaults[key]??''
 const required=['name','host','port','group','os','max_bytes','sender','bind_dn','base_dn'].includes(key)
 if(key==='command_ids')return <div key={key}>{commands.rows.filter(c=>c.approved).map(c=><label className="row" key={c.id}><input type="checkbox" name={key} value={c.id} defaultChecked={row.command_ids?.includes(c.id)}/>{c.os} · {c.command} v{c.version}</label>)}</div>
 return <label key={key}>{t(names[key],key==='monitor_polling'?'Enable verified log polling (gaps or duplicates possible)':key.replaceAll('_',' '))}
 {options[key]?<select onChange={e=>key==='os'&&setPlatform(e.target.value)} required={required} name={key} defaultValue={val} key={options[key].length}>{!required&&<option value="">—</option>}{options[key].map((o:any)=><option key={o.id||o} value={o.id||o}>{o.name||o}</option>)}</select>:
 key==='enabled'||key==='ping_enabled'||key==='ping_via_jump'||key==='monitor_polling'?<input type="checkbox" name={key} defaultChecked={val}/>:
 key==='notes'?<textarea name={key} rows={3} defaultValue={val}/>:
 key==='private_key'||key==='mappings'?<textarea rows={6} name={key} autoComplete="off" spellCheck={false} defaultValue={key==='mappings'?JSON.stringify(row[key]||[],null,2):''}/>:
 <input onChange={e=>key==='contexts'&&setScopes(list(e.target.value))} name={key} type={['password','passphrase'].includes(key)?'password':typeof defaults[key]==='number'?'number':'text'} autoComplete="new-password" defaultValue={['password','passphrase'].includes(key)?'':Array.isArray(val)?val.join(', '):val} required={required}/>}</label>
 })}</div>
 {path==='devices'&&<LegacySSH row={row}/>}
 {path==='devices'&&scoped&&scopes.length>0&&<small>{t('空欄なら機器の認証情報のまま切り替えます（FortiOS 7.0 以降の sudo、ASA の changeto、PAN-OS の target-vsys）。専用アカウントを使う場合だけ選択します。','Leave empty to switch with the device credentials (FortiOS 7.0+ sudo, ASA changeto, PAN-OS target-vsys). Choose a scoped account only when needed.')}</small>}
 {path==='devices'&&scoped&&scopes.map(x=><label key={x}>{x} · {t('専用の認証情報（任意）','Scoped credentials (optional)')}<select name={'credential:'+x} defaultValue={row.context_credentials?.[x]||''} key={creds.rows.length}><option value="">{t('機器と同じ','Same as device')}</option>{creds.rows.map(r=><option value={r.id} key={r.id}>{r.name}</option>)}</select></label>)}
 {path==='settings/ldap'&&<code>{'[{"dn":"CN=Ops,OU=Groups,DC=example,DC=org","role":"Operator","groups":["default"]}]'}</code>}
 {fields[path].includes('fingerprint')&&<small>{t('鍵指紋は信頼できる別経路で確認してください。','Verify fingerprints independently.')}</small>}
 {problem}<button className="primary" disabled={busy}>{t('保存','Save')}</button></form>
}
export function Admin({admin}:{admin:boolean}){
 const [path,set]=useState(admin?'device-groups':'audit-logs')
 const names:Record<string,string>={users:t('ユーザー・権限','Users'),'address-groups':t('宛先グループ','Address groups'),'device-groups':t('グループ','Groups'),credentials:t('認証情報','Credentials'),'jump-servers':t('踏み台','Jump hosts'),commands:t('コマンド','Commands'),'command-profiles':t('プロファイル','Profiles'),'settings/ldap':'LDAP / AD','settings/smtp':'SMTP','audit-logs':t('監査','Audit'),'system/health':t('稼働状態','Health')}
 return <><div className="nav mb-4">{Object.keys(names).filter(k=>admin||k==='audit-logs').map(k=><button className={path===k?'picked':''} key={k} onClick={()=>set(k)}>{names[k]}</button>)}</div>
 <div className="card"><h2>{names[path]}</h2><Resource path={path} key={path}/></div></>
}
function Resource({path}:{path:string}){
 const [row,set]=useState<Row|null>(null)
 const detail=path.includes('/')
 const q=useQuery({queryKey:[path],queryFn:()=>api(path),enabled:detail})
 const {rows,error}=useRows(path,!detail)
 const {run,busy,problem}=useAction()
 const [msg,note]=useState('')
 const [report,display]=useState<Row|null>(null)
 if(path==='system/health')return <><ErrorBox error={q.error}/>{problem}{q.data&&<>
 <h3>{t('監視設定','Monitoring')}</h3>
 <label className="row wrap"><input type="checkbox" checked={!!q.data.ping_enabled} disabled={busy} onChange={e=>{
 const enabled=e.target.checked
 if(confirm(enabled?t('定期 Ping を再開しますか？','Resume scheduled pings?'):t('全機器の定期 Ping を停止しますか？','Stop scheduled pings for all devices?')))run(async()=>{await api('settings/ping',{enabled},'PUT');await q.refetch()})
 }}/>{t('システム全体の定期 Ping','Scheduled pings across all devices')}</label>
 <hr/><h3>{t('ログ保存領域','Log storage')}</h3>
 <p>{q.data.level} · {Number(q.data.percent).toFixed(1)}% · {size(q.data.free)} {t('空き','free')}</p>
 <button disabled={busy} onClick={()=>run(async()=>{display(null);display(await api('system/storage?verify=1'))})}>{t('整合性を検証','Verify integrity')}</button>
 {report&&<Grid columns={[t('項目','Check'),t('件数','Count'),t('対象','Items')]} rows={['missing','corrupt','orphan'].map((key,i)=>[t(['欠落','破損','未登録'][i],key),report[key].length,report[key].length>0&&<details><summary>{t('表示','View')}</summary><pre>{report[key].join('\n')}</pre></details>])}/>}
 </>}</>
 if(detail)return <><ErrorBox error={q.error}/>{q.data&&<Editor key={path} path={path} row={q.data} close={()=>note(t('保存しました','Saved'))}/>}<button disabled={busy} onClick={()=>{note('');run(async()=>{const result=await api(path+'/test',{});note(result.status)})}}>{t('保存済み設定の接続テスト','Test saved settings')}</button>{problem}<p>{msg}</p></>
 return <><ErrorBox error={error}/>{problem}
 {fields[path]&&<button className="my-3" onClick={()=>set({})}>＋ {t('登録','Add')}</button>}
 {row&&<Modal title={row.name||t('登録','Add')} close={()=>set(null)}><Editor row={row} path={path} close={()=>set(null)}/></Modal>}
 {path==='users'?<Grid columns={[t('ユーザー','User'),t('認証','Provider'),t('ロール','Roles'),t('グループ','Groups'),t('機密ログ権限','Sensitive log access'),t('状態','Status')]} rows={rows.map(u=>[u.username,u.provider,u.roles.join(', '),u.groups.join(', '),<div>{['raw','export_sensitive'].map((key,i)=>{
 const values:string[]=u.permissions||[]
 const label=t(['原本を閲覧','機密ログを ZIP 出力'][i],['Read originals','Export sensitive ZIP'][i])
 return <label key={key}><input disabled={busy||query.getQueryData<Me>(['me'])?.provider!=='local'} type="checkbox" checked={values.includes(key)} onChange={e=>{
 const add=e.target.checked
 if(confirm([u.username,label,add?t('許可しますか？','Allow?'):t('取り消しますか？','Revoke?')].join(' · ')))run(()=>api('users/'+u.id,{permissions:add?[...values,key]:values.filter(k=>k!==key)},'PATCH'))
 }}/>{label}</label>
 })}</div>,<button disabled={busy||u.provider==='local'} onClick={()=>confirm(u.username+' · '+(u.enabled?t('無効化','Disable'):t('有効化','Enable')))&&run(()=>api('users/'+u.id,{enabled:!u.enabled},'PATCH'))}>{u.enabled?t('無効化','Disable'):t('有効化','Enable')}</button>])}/>:path==='audit-logs'?<Grid columns={['JST',t('ユーザー','Actor'),t('操作','Action'),t('対象','Resource')]} rows={rows.map(r=>[date(r.created_at),r.actor,r.action,r.resource])}/>:
 path==='commands'?<Grid columns={['OS',t('分類','Category'),t('名称','Name'),t('コマンド','Command'),t('版','Version'),t('承認','Approval'),t('制限時間','Timeout')]} rows={rows.map(c=>[c.os,t(c.category_ja||'',c.category_en||''),t(c.title_ja||c.code,c.title_en||c.code),c.command,c.version,<button disabled={busy} onClick={()=>confirm(c.command)&&run(()=>api(path,{id:c.id,approved:!c.approved}))}>{c.approved?t('承認取消','Revoke'):t('承認','Approve')}</button>,<button disabled={busy||rows.some(other=>other.os===c.os&&other.code===c.code&&other.version>c.version)} onClick={()=>{
 const input=prompt(t('新しい版の制限時間（秒）。作成後に承認が必要です。','New revision timeout (seconds). Approval required.'),String(c.timeout||60))
 if(input)run(()=>api(path,{id:c.id,timeout:Number(input)}))
 }}>{c.timeout||60}s · {t('新版','Revise')}</button>])}/>:
 <Grid columns={[t('名前','Name'),t('詳細','Details'),'']} rows={rows.map(r=>[r.name,r.host||r.username||r.addresses?.join(', ')||r.command_ids?.length||'—',path!=='device-groups'&&<button onClick={()=>set(r)}>{path==='command-profiles'?t('新版を作成','Revise'):t('編集','Edit')}</button>])}/>}
 </>
}

'use strict'
const $=s=>document.querySelector(s), all=s=>Array.from(document.querySelectorAll(s))
const esc=x=>String(x).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;')
const icon=k=>k?`<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${icons[k]}</svg>`:''
const btn=(id,label,k='',cls='')=>`<button data-action="${id}" class="${cls}">${icon(k)}${label}</button>`
const date=t=>new Date(t*1000).toLocaleString('sv-SE',{timeZone:'Asia/Tokyo'}).slice(5,16)
const table=(headers,rows)=>`<div class="scroll"><table><thead><tr>${headers.map(x=>`<th>${x}</th>`).join('')}</tr></thead><tbody>${rows.map(r=>`<tr>${r.map(x=>`<td>${x}</td>`).join('')}</tr>`).join('')}</tbody></table>${rows.length?'':'—'}</div>`
const tag=x=>`<span class="tag ${x==='DOWN'?'bad':['SUCCESS','UP'].includes(x)?'':'warn'}">${x}</span>`
const opts=arr=>arr.map(x=>`<option>${esc(x)}</option>`).join('')
const t=(ja,en)=>localStorage.lang==='en'?en:ja
const menu=()=>t('ダッシュボード デバイス ログ取得 取得履歴 差分比較 Termon スケジュール メール履歴 管理','Dashboard Devices Capture History Diff Termon Schedule Mail Administration').split(' ')
const symbols='LayoutDashboard Server SquareTerminal History GitCompare Terminal CalendarDays Mail Settings'.split(' ')
let s,page=0,chosen=new Set(),save=false,stopping=false
const hosts=new Set(),streams=new Map()
const modal=$('dialog')
function popup(title,html){
 modal.innerHTML=`<div class="title"><h2>${title}</h2>${btn('close','','X','flat')}</div>${html}`
 if(!modal.open)modal.showModal()
}
async function api(op,p={}){
 const res=await fetch('/api',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({op,...p})})
 if(!res.ok)throw Error(op)
 return op==='zip'?res.blob():res.json()
}
function download(name,data){
 const a=document.createElement('a')
 a.href=URL.createObjectURL(new Blob([data]));a.download=name;a.click()
 setTimeout(()=>URL.revokeObjectURL(a.href),5000)
}
function navigate(i){
 page=i;chosen.clear();modal.close();$('aside').className='';draw()
}
function draw(){
 const names=menu(),dark=localStorage.dark==='1'
 document.body.classList.toggle('dark',dark)
 document.documentElement.lang=localStorage.lang||'ja'
 $('aside').innerHTML=`<div class="brand"><svg viewBox="0 0 64 56" aria-hidden="true"><defs><linearGradient id="silk" x2="0" y2="1"><stop stop-color="#ffdaeb"/><stop offset=".48" stop-color="#ff91bd"/><stop offset="1" stop-color="#de508b"/></linearGradient></defs><g fill="url(#silk)" stroke="#c34177" stroke-width="1.6" stroke-linejoin="round"><path d="M29 22Q25 37 10 45L21 44L24 53Q34 41 32 26Q30 41 40 53L43 44L54 45Q39 37 35 22Z"/><path d="M32 20C7 -6 2 4 3 22S17 35 32 25C47 35 60 40 61 22S57 -6 32 20Z"/><path d="M13 16L29 23L14 26M51 16L35 23L50 26" fill="none"/><rect x="25" y="15" width="14" height="15" rx="6"/></g><path d="M9 13Q10 5 19 12M55 13Q54 5 45 12M29 20L31 18" fill="none" stroke="white" stroke-width="3" stroke-linecap="round"/></svg>Jasmine Hub</div>`+
 names.map((x,i)=>({0:'<small>WORKSPACE</small>',6:'<small>OPERATIONS</small>'}[i]||'')+btn('go:'+i,x,symbols[i],page===i?'active':'')).join('')+
 '<div class="account row"><div class="avatar">JD</div>Jasmine Demo</div>'
 $('header').innerHTML=`<nav>${btn('menu','','Menu','mobile')}<span class="desktop">Workspace　 / </span><b>${names[page]}</b></nav><nav><span class="tag warn">${t('模擬環境','Simulation')}</span>${btn('lang',t('EN','日本語'),'Languages')}${btn('theme','',dark?'Sun':'Moon')}${btn('refresh','','RefreshCw')}</nav>`
 $('section').innerHTML=`<div class="title"><h1>${names[page]}</h1>${page===0?btn('go:2',t('ログを取得','New capture'),'Plus','primary'):''}</div>`+[home,inventory,inventory,inventory,diff,monitor,schedules,mail,admin][page]()
 if([1,2,3].includes(page))filter()
 if(page===5)showStream()
}
function home(){
 const total=s.devices.length,issues=s.devices.filter(d=>d.status!=='UP')
 const stats=['UP','DEGRADED','DOWN','UNKNOWN'].map((k,i)=>[k,s.devices.filter(d=>d.status===k).length,['#48baa7','#efa639','#ed4a71','#998bb0'][i]])
 const next=s.schedules.filter(a=>a.enabled).sort((a,b)=>a.next-b.next)[0]
 const points=[[68,118],[150,50],[206,160],[288,100],[365,35],[400,166],[485,80]]
 return `<div class="hero"><svg class="map" viewBox="0 0 520 220"><defs><pattern id="dots" width="13" height="13" patternUnits="userSpaceOnUse"><circle cx="3" cy="3" r="1" fill="currentColor" opacity=".24"/></pattern></defs><rect width="100%" height="100%" fill="url(#dots)"/><path d="M0 165L68 118 150 50 206 160 288 100 365 35 400 166 485 80 530 120M68 118L206 160 400 166 288 100 150 50 365 35 485 80 288 100" fill="none" stroke="var(--accent)" opacity=".55"/>${points.map(([x,y],i)=>`<g transform="translate(${x} ${y})" fill="${i===5?'#ffcb68':'var(--spark)'}"><circle r="23" opacity=".09"/><circle r="13" opacity=".24"/><path d="M0 -12Q1 -1 10 0Q1 1 0 12Q-1 1 -10 0Q-1 -1 0 -12"/></g>`).join('')}</svg>
 <div><div class="row">${icon('Activity')} ${t('ネットワーク正常率','Devices up')} <small>ICMP</small></div>
 <strong>${(stats[0][1]/total*100).toFixed(1)}%</strong>　<small>${total} ${t('台を監視中','devices monitored')}</small>
 <div class="bar">${stats.map(([k,n,c])=>n?`<i style="flex:${n};background:${c}"></i>`:'').join('')}</div>
 <div class="row between">${stats.filter((r,i)=>i<3||r[1]).map(([k,n,c])=>`<small><i class="dot" style="--c:${c}"></i>${k} <b>${n}</b></small>`).join('')}</div></div></div>
 <div class="metrics">${[['Layers',t('実行中のジョブ','Active jobs'),s.jobs.filter(j=>j.status==='RUNNING').length],['HardDrive',t('ログ使用量','Log storage'),(s.logs.reduce((a,l)=>a+l.size,0)/1024).toFixed(1)+' KB'],['CalendarDays',t('次回の取得 · JST','Next run · JST'),next?date(next.next):'—']].map(([k,label,value])=>`<div class="card row"><span class="icon">${icon(k)}</span><div><small>${label}</small><b>${value}</b></div></div>`).join('')}</div>
 <div class="grid"><div class="card"><div class="row between"><h2>${t('最近のログ取得','Recent captures')}</h2>${btn('go:3',t('すべて表示','View all'),'ArrowRight','flat')}</div>
 ${table([menu()[1],t('取得日時','Time')+' · JST',t('結果','Result')],s.logs.slice(0,5).map(l=>[btn('view:'+l.id,l.name,'Server','flat'),date(l.time),tag(l.status)]))}</div>
 <div class="card"><div class="row between"><h2>${t('要確認のデバイス','Needs attention')}</h2>${btn('go:1',String(issues.length),'ArrowRight','flat')}</div>${issues.slice(0,5).map(d=>`<div class="item row between"><div><b>${d.name}</b><br><small>${d.host} · ${d.site}</small></div>${tag(d.status)}</div>`).join('')||'OK'}</div></div>`
}
const jobs=()=>s.jobs.slice(0,10).map(j=>`<div class="item row wrap">${date(j.time)} · ${j.id.slice(0,8)} ${tag(j.status)} ${j.done}/${j.targets.length} ${j.status==='RUNNING'?btn('cancel:'+j.id,t('中止','Cancel')):''}</div>`).join('')
function inventory(){
 const history=page===3
 return `<div class="card"><div class="row wrap">${icon('Search')}<input id="query" placeholder="${history?t('機器・日時・コマンド・ジョブ','Device, time, command, job'):t('名前・IP','Name, IP')}">${history?'':['os','site','group','status'].map(k=>`<select data-key="${k}"><option value="">${k.toUpperCase()}</option>${opts([...new Set(s.devices.map(d=>d[k]))])}</select>`).join('')}</div>
 <div class="row wrap"><b id="count"></b>${page===1?btn('add',t('登録','Add'),'Plus')+btn('csv','CSV','Download')+btn('ping','Ping')+btn('ssh','SSH'):''}
 ${history?btn('zip','ZIP','Download')+btn('mail',t('模擬送信','Simulate mail'),'Mail')+btn('delete',t('削除','Delete'),'Trash2'):btn('plan',t('取得設定','Configure capture'),'SquareTerminal','primary')}</div><div id="results"></div></div>${page===2?'<div class="card"><h2>Jobs</h2><div id="jobs">'+jobs()+'</div></div>':''}`
}
let visible=[]
function filter(){
 const h=page===3,q=$('#query').value.toLowerCase()
 const rows=(h?s.logs:s.devices).filter(r=>(JSON.stringify(r)+(h?date(r.time):'')).toLowerCase().includes(q)&&all('[data-key]').every(a=>!a.value||r[a.dataset.key]===a.value))
 visible=rows.map(r=>r.id)
 $('#count').textContent=chosen.size+t(' 件選択',' selected')
 $('#results').innerHTML=table([`<input type="checkbox" id="all" ${rows.length&&rows.every(r=>chosen.has(r.id))?'checked':''}>`,menu()[1],...(h?['JST','Job','Command','Bytes']:['IP','OS','Site','Group','Ping','RTT'])],rows.map(r=>[`<input type="checkbox" data-id="${r.id}" ${chosen.has(r.id)?'checked':''}>`,...(h?[btn('view:'+r.id,r.name,'','flat'),date(r.time),r.job.slice(0,8),Object.keys(r.offsets).join(', '),r.size]:[r.name,r.host,r.os,r.site,r.group,tag(r.status),r.rtt?r.rtt+' ms':'—'])]))
}
function diff(){
 return `<div class="card">${['A','B'].map((k,i)=>`<div class="row wrap">${k}<select id="${k}">${s.logs.map((l,j)=>`<option value="${l.id}" ${i===j?'selected':''}>${l.name} ${esc((l.scopes||[]).join(', '))} · ${date(l.time)} · ${l.id.slice(0,6)}</option>`).join('')}</select><input type="file" id="file${k}"></div>`).join('')}
 <div class="row wrap"><select id="command"><option value="">${t('全文','Full text')}</option>${opts([...new Set(s.logs.flatMap(l=>Object.keys(l.offsets)))])}</select><label><input type="checkbox" id="spaces">${t('空白を正規化','Normalize spaces')}</label>${btn('compare',menu()[4],'GitCompare','primary')}${btn('txt','TXT','Download')}</div><pre id="result"></pre></div>`
}

const eligible=()=>s.devices.filter(d=>['IOS','IOS-XE'].includes(d.os))
function monitor(){
 const live=streams.size>0
 return `<div class="card"><div class="row wrap between"><b>IOS / IOS-XE · ${hosts.size} / 20</b>
 <label><input type="checkbox" id="save" ${live?'disabled':''} ${save?'checked':''}>${t('停止時にホスト別に保存','Save per host on stop')}</label>
 ${live?btn('stop',t('すべて停止','Stop all'),'X'):btn('start',t('監視開始','Start'),'Play','primary')}</div>
 ${live?'':`<small>${t('直近1万行を保持。再読み込みで未保存のログは消えます。','Latest 10,000 lines per host. Reloading discards unsaved logs.')}</small><div class="hosts">${eligible().map(d=>`<label><input type="checkbox" data-host="${d.id}" ${hosts.has(d.id)?'checked':''}><span>${d.name}<br><small>${d.host} · ${d.os}</small></span></label>`).join('')}</div>`}
 </div>${live?`<input id="search" placeholder="${t('全ホストを絞り込み','Filter all streams')}"><div class="streams">${eligible().filter(d=>streams.has(d.id)).map(d=>`<div><h2>${d.name} <small>${d.host}</small></h2><pre id="term-${d.id}"></pre></div>`).join('')}</div>`:''}`
}
function showStream(){
 if(page!==5||!streams.size)return
 const query=$('#search').value
 for(const [id,lines] of streams){
  const el=$('#term-'+id)
  el.textContent=lines.filter(l=>l.includes(query)).join('\n')
  el.scrollTop=el.scrollHeight
 }
}
setInterval(()=>{
 if(!streams.size||stopping)return
 for(const lines of streams.values()){
  lines.push(new Date().toISOString()+' '+(Math.random()<.5?'%LINK-3-UPDOWN: Ethernet1/1 up':'%LINEPROTO-5-UPDOWN: Protocol up'))
  if(lines.length>10000)lines.shift()
 }
 showStream()
},1500)
const scopeType=os=>({FortiOS:'VDOM','PAN-OS':'VSYS',ASA:'Context'}[os]||'VRF')
function scopes(rows){
 return `<h2>${t('仮想ルーター・コンテキスト','Virtual routing contexts')}</h2>
 <small>${t('空欄は既定。複数はカンマ区切り（最大16件）。模擬取得のみ。','Blank for default. Up to 16 comma-separated names. Simulation only.')}</small>
 ${rows.map(d=>`<label class="scope">${d.name} · ${scopeType(d.os)}<input data-scope="${d.id}" placeholder="${({FortiOS:'root, guest','PAN-OS':'vsys1, vsys2',ASA:'admin, guest'}[d.os]||'blue, red')}"></label>`).join('')}`
}
function schedules(){
 return `<div class="card">${btn('go:2',t('対象を選んで追加','Select targets to add'),'Plus','primary')}${s.schedules.map(a=>`<div class="item row between wrap"><div>${s.devices.filter(d=>a.targets.includes(d.id)).map(d=>d.name+(a.contexts?.[d.id]?.length?' · '+scopeType(d.os)+' '+esc(a.contexts[d.id].join(' / ')):'')).join(', ')}<br><small>${a.cmd.join(', ')} · ${a.interval/60} min · ${a.enabled?date(a.next)+' JST':'OFF'}</small></div>${btn('toggle:'+a.id,a.enabled?t('一時停止','Pause'):t('再開','Resume'))}</div>`).join('')}</div>`
}
function mail(){
 return `<div class="card">${btn('go:3',t('履歴から選択','Choose logs'),'History')}${table(['JST','To','Files','Bytes','Status'],s.mail.map(m=>[date(m.time),esc(m.to),m.ids.length,m.size,tag('SIMULATED')]))}</div>`
}
function admin(){
 return `<div class="card"><h2>${t('登録コマンド · 実機未検証','Registered commands · unverified')}</h2>${table(['OS','Basic','Full Status'],Object.entries(s.commands).map(([os,v])=>[os,v[0],v.join(', ')]))}</div><div class="card"><h2>${t('操作履歴','Audit')}</h2>${table(['JST','Action','IDs'],s.audit.map(a=>[date(a.time),a.action,a.ids.map(i=>esc(i).slice(0,8)).join(', ')]))}</div>`
}
document.oninput=e=>{
 if(e.target.id==='query')filter()
 if(e.target.id==='search')showStream()
}
document.onchange=e=>{
 const el=e.target
 if(el.id==='save')save=el.checked
 if(el.dataset.host){
  if(el.checked&&hosts.size>=20){el.checked=false;return alert(t('最大20台です','Up to 20 hosts'))}
  el.checked?hosts.add(el.dataset.host):hosts.delete(el.dataset.host)
  $('.card b').textContent='IOS / IOS-XE · '+hosts.size+' / 20'
 }
 if(el.id==='profile')all('[name=cmd]').forEach((a,i)=>a.checked=i===0||el.selectedIndex===1)
 if(el.dataset.id||el.id==='all'||el.dataset.key){
 for(const id of el.id==='all'?visible:el.dataset.id?[el.dataset.id]:[])el.checked?chosen.add(id):chosen.delete(id)
 filter()
 }
}
const fields=['name','host','os','site','group']
async function action(op,id){
 const ids=[...chosen],rows=s.devices.filter(d=>chosen.has(d.id))
 const run=async(name,p,to=page)=>{s=await api(name,p);navigate(to)}
 if(['ping','ssh','plan','zip','mail','delete'].includes(op)&&!ids.length)return alert(t('対象を選択してください','Select rows first'))
 switch(op){
 case 'menu':$('aside').classList.toggle('open');break
 case 'close':modal.close();break
 case 'go':navigate(+id);break
 case 'theme':localStorage.dark=localStorage.dark==='1'?'0':'1';draw();break
 case 'lang':localStorage.lang=t('en','ja');draw();break
 case 'refresh':s=await api('state');draw();break
 case 'view':popup('Log',`<pre>${esc(await api('view',{ids:[id]}))}</pre>`);break
 case 'add':popup(t('機器登録','Add device'),`<div class="row wrap">${fields.map(k=>k==='os'?`<select id="os">${opts(Object.keys(s.commands))}</select>`:`<input id="${k}" placeholder="${k}">`).join('')}${btn('register','OK','','primary')}</div>CSV · ${fields.join(',')}<div class="row wrap"><input type="file" id="csv">${btn('import',t('読込','Import'))}</div>`);break
 case 'register':await run('add',{rows:[Object.fromEntries(fields.map(k=>[k,$('#'+k).value.trim()]))]});break
 case 'csv':download('devices.csv',[fields.join(','),...s.devices.map(d=>fields.map(k=>d[k]).join(','))].join('\n'));break
 case 'import':{
 const [head,...lines]=(await $('#csv').files[0].text()).trim().split(/\r?\n/)
 if(head!==fields.join(',')||!lines.length||lines.some(l=>l.split(',').length!==5))throw Error()
 if(confirm(lines.join('\n')))await run('add',{rows:lines.map(l=>Object.fromEntries(fields.map((k,i)=>[k,l.split(',')[i]])))})
 break}
 case 'ping':popup('Ping · Simulation',`<div class="row"><select id="received">${opts(['2 / 2','1 / 2','0 / 2'])}</select>${btn('probe','OK')}</div>`);break
 case 'probe':await run('ping',{ids,received:parseInt($('#received').value)});break
 case 'ssh':popup('SSH · Simulation',rows.map(d=>`${d.name} · ${d.host}:22 · ${tag('NO HOST KEY')}`).join('<br>'));break
 case 'plan':{
 const common=s.commands[rows[0].os].filter(c=>rows.every(d=>s.commands[d.os].includes(c)))
 popup(t('取得設定','Capture plan'),`${rows.map(d=>d.name).join(', ')}<hr>${common.length?`${scopes(rows)}<hr><select id="profile">${opts(['Basic','Full Status'])}</select>${common.map((c,i)=>`<label class="item"><input type="checkbox" name="cmd" value="${esc(c)}" ${i?'':'checked'}>${c}</label>`).join('')}<div class="row wrap">${btn('capture',t('今すぐ取得','Run now'),'Play','primary')}<select id="interval">${[60,3600,86400,604800].map(n=>`<option value="${n}">${n/60} min</option>`).join('')}</select>${btn('schedule',menu()[6],'CalendarDays')}</div>`:t('共通コマンドがありません。OS別に選択してください','Select devices with compatible commands')}`)
 break}
 case 'schedule':case 'capture':{
 const cmd=all('[name=cmd]:checked').map(a=>a.value)
 if(!cmd.length)throw Error()
 const contexts=Object.fromEntries(all('[data-scope]').map(a=>[a.dataset.scope,a.value.trim()?a.value.split(',').map(x=>x.trim()):[]]))
 const summary=rows.map(d=>d.name+' · '+scopeType(d.os)+' '+(contexts[d.id].join(', ')||'default')).join('\n')
 if(confirm(summary+'\n'+cmd.join(', ')))await run(op,{targets:ids,cmd,contexts,interval:+$('#interval').value},op==='capture'?2:6)
 break}
 case 'toggle':case 'cancel':await run(op,{ids:[id]});break
 case 'zip':download('logs.zip',await api('zip',{ids}));break
 case 'delete':if(confirm(t('完全に削除しますか？','Delete permanently?')+' '+ids.length+' logs\n'+s.logs.filter(l=>chosen.has(l.id)).map(l=>l.name+' · '+l.size+' B').join('\n')))await run(op,{ids});break
 case 'mail':{
 const to=prompt(t('模擬送信先（実際には送信されません）','Simulated recipient only'))
 if(to)await run(op,{ids,to},7)
 break}
 case 'compare':{
 const files=[$('#fileA').files[0],$('#fileB').files[0]].filter(Boolean)
 const result=await api('diff',{files:await Promise.all(files.map(f=>f.text())),ids:files.length?[]:[$('#A').value,$('#B').value],cmd:$('#command').value,spaces:$('#spaces').checked})
 $('#result').innerHTML=result?result.split('\n').map(l=>`<span style="color:${l.startsWith('-')?'#ff97a0':l.startsWith('+')?'#55ebac':'#dae4ee'}">${esc(l)}</span>`).join('\n'):t('差分なし','Identical')
 break}
 case 'txt':download('diff.txt',$('#result').textContent);break
 case 'start':
 if(!hosts.size)return alert(t('ホストを選択してください','Select hosts'))
 for(const d of eligible())if(hosts.has(d.id))streams.set(d.id,[d.name+' · CONNECTED · SIMULATION'])
 draw();break
 case 'stop':
 if(stopping)return
 stopping=true
 try{
  for(const [key,lines] of streams){
   if(save)s=await api('monitor',{ids:[key],text:lines.join('\n')+'\n'})
   streams.delete(key)
  }
 }finally{stopping=false;draw()}
 break
 }
}
function error(){alert(t('処理できませんでした。入力内容、重複、サーバー接続を確認してください。','Check input, duplicates and server connection.'))}
document.onclick=e=>{
 const b=e.target.closest('button')
 if(!e.target.closest('aside')&&b?.dataset.action!=='menu')$('aside').classList.remove('open')
 if(b)action(...b.dataset.action.split(':')).catch(error)
}
async function boot(){
 s=await api('state');draw()
 setInterval(async()=>{
 if(modal.open||![0,2].includes(page))return
 const state=await api('state')
 if(page===0){s=state;draw()}
 else if(page===2){s=state;$('#jobs').innerHTML=jobs()}
 },3000)
}
boot().catch(error)

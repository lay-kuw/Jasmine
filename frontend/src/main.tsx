import {useState,useEffect} from 'react'
import {createRoot} from 'react-dom/client'
import {QueryClientProvider,useQuery} from '@tanstack/react-query'
import {useTranslation} from 'react-i18next'
import {LayoutDashboard,Server,SquareTerminal,History,GitCompare,Terminal,CalendarDays,Mail,Settings,Menu,Sun,Moon,LogOut,RefreshCw,Activity,Plus,Languages,HardDrive,Layers} from 'lucide-react'
import {api,query,t,refresh,useRows,Tag,date,size,Grid,useAction,ErrorBox,type Me} from './core'
import {Devices,Schedule} from './devices'
import {HistoryView,Compare,MailView} from './history'
import {Admin} from './admin'
import {Termon} from './termon'
import bow from './bow.svg'
import map from './map.svg'
import './base.css'

const brand=<div className="brand"><img src={bow} alt=""/>Jasmine Hub</div>
function App(){
 const {i18n}=useTranslation()
 const [dark,setDark]=useState(localStorage.dark==='1'),[page,go]=useState(0),[open,show]=useState(false)
 const [local,setLocal]=useState(false),[expired,setExpired]=useState(false)
 const {busy,problem,run}=useAction()
 const {data:me,isLoading}=useQuery<Me|null>({queryKey:['me'],queryFn:()=>api('auth/me').catch(()=>null),refetchInterval:60000})
 useEffect(()=>{
 if(!me?.id)return
 let last=0,timer=0
 // Deferred so that the click on "Sign out" does not race the logout request.
 const activity=(e:Event)=>{
 const now=Date.now()
 if(!e.isTrusted||document.hidden||now-last<60000)return
 last=now
 timer=window.setTimeout(()=>api('auth/activity',{}).catch(()=>{}),1000)
 }
 const events=['pointerdown','keydown','wheel','touchstart']
 events.forEach(name=>window.addEventListener(name,activity,{passive:true}))
 return()=>{window.clearTimeout(timer);events.forEach(name=>window.removeEventListener(name,activity))}
 },[me?.id])
 useEffect(()=>{const out=(event:Event)=>{if(query.getQueryData(['me']))setExpired(event instanceof CustomEvent&&event.detail==='expired');query.setQueryData(['me'],null);go(0);show(false)};window.addEventListener('signedout',out);return()=>window.removeEventListener('signedout',out)},[])
 useEffect(()=>{document.body.classList.toggle('dark',dark);document.documentElement.lang=i18n.language;localStorage.dark=dark?'1':'0';localStorage.lang=i18n.language},[dark,i18n.language])
 useEffect(()=>{if(me?.prefs?.lang){i18n.changeLanguage(me.prefs.lang);setDark(me.prefs.dark)}},[me?.id])
 function prefer(lang:string,mode:boolean){
  i18n.changeLanguage(lang);setDark(mode)
  if(me)run(async()=>{query.setQueryData(['me'],await api('auth/me',{lang,dark:mode},'PATCH'))})
 }
 const settings=<><button type="button" onClick={()=>prefer(t('en','ja'),dark)}><Languages/>{t('EN','日本語')}</button><button type="button" aria-label={t('テーマ切替','Toggle theme')} data-action="theme" onClick={()=>prefer(i18n.language,!dark)}>{dark?<Sun/>:<Moon/>}</button></>
 if(isLoading)return <div className="login">{brand}</div>
 if(!me)return <div className="login"><div className="card">{brand}{expired&&<p role="alert" className="notice">{t('セッションが失効しました。もう一度ログインしてください。','Your session expired. Please sign in again.')}</p>}<form className="fields" onSubmit={e=>{e.preventDefault();const f=new FormData(e.currentTarget);run(async()=>{await api('auth/login',{...Object.fromEntries(f),provider:local?'local':'ldap'});setExpired(false);query.setQueryData(['me'],await api('auth/me'));go(0)})}}>
 <h2>{local?t('緊急管理者','Emergency administrator'):'LDAP / Active Directory'}</h2>
 <label>{t('ユーザー名','Username')}<input name="username" autoComplete="username" required/></label><label>{t('パスワード','Password')}<input name="password" type="password" autoComplete="current-password" required/></label>
 {problem}<button className="primary" disabled={busy}>{t('ログイン','Sign in')}</button><button className="flat" type="button" onClick={e=>{e.currentTarget.form?.reset();setLocal(!local)}}>{local?t('LDAP でログイン','LDAP sign-in'):t('緊急管理者ログイン','Emergency sign-in')}</button></form></div><nav>{settings}</nav></div>
 const roles=me.roles.map(x=>x.toLowerCase()),admin=roles.includes('admin'),edit=admin||roles.includes('operator'),audit=admin||roles.includes('auditor')
 const icons=[LayoutDashboard,Server,SquareTerminal,History,GitCompare,Terminal,CalendarDays,Mail,Settings]
 const names=t('ダッシュボード デバイス ログ取得 取得履歴 差分比較 Termon スケジュール メール履歴 管理','Dashboard Devices Capture History Diff Termon Schedule Mail Administration').split(' ')
 const visible=[true,true,edit,true,true,edit,edit,edit,audit]
 const active=visible[page]?page:0
 return <><aside className={open?'open':''}>{brand}{icons.map((Icon,i)=>visible[i]&&<div key={i}>{(i===0||i===6)&&<small className="block">{i?t('運用','OPERATIONS'):t('ワークスペース','WORKSPACE')}</small>}<button className={'w-full '+(active===i?'active':'')} onClick={()=>{show(false);go(i)}}><Icon/>{names[i]}</button></div>)}
 <div className="account row"><div><b>{me.username}</b><br/>{me.roles.join(' · ')}</div><button aria-label={t('ログアウト','Sign out')} onClick={()=>run(async()=>{await api('auth/logout',{});query.removeQueries({predicate:q=>q.queryKey[0]!=='me'});window.dispatchEvent(new Event('signedout'))})}><LogOut/></button></div></aside>
 <main onClick={()=>open&&show(false)}><header><nav><button className="mobile" onClick={()=>show(true)}><Menu/></button><span className="desktop">{t('ワークスペース','Workspace')} / </span><b>{names[active]}</b></nav><nav>{settings}<button aria-label={t('更新','Refresh')} onClick={()=>refresh()}><RefreshCw/></button></nav></header>
 <section><div className="title"><h1>{names[active]}</h1>{edit&&active===0&&<button className="primary" onClick={()=>go(2)}><Plus/>{t('ログを取得','New capture')}</button>}</div>{problem}
 {active===0&&<Home go={go} edit={edit}/>}
 {(active===1||active===2)&&<Devices key={active} capture={active===2} admin={admin} edit={edit} go={go}/>}
 {active===3&&<HistoryView permissions={me.permissions||[]} admin={admin} edit={edit} go={go}/>}
 {active===4&&<Compare edit={edit} go={go}/>}
 {edit&&<div hidden={active!==5}><Termon go={go}/></div>}
 {active===6&&<Schedule go={go}/>}
 {active===7&&<MailView/>}
 {active===8&&<Admin admin={admin}/>}</section></main></>
}
function Home({go,edit}:{go:(i:number)=>void,edit:boolean}){
 const devices=useRows('devices',true,15000),logs=useRows('captures',true,15000),jobs=useRows('jobs',edit,10000),plans=useRows('schedules',edit,30000)
 const all=devices.rows.filter(d=>d.enabled!==false&&d.ping_enabled!==false),issues=all.filter(d=>d.status!=='UP')
 const up=all.length-issues.length
 const stats=['UP','DEGRADED','DOWN','UNKNOWN','STALE','PROBE_ERROR'].map((v,i)=>({v,count:all.filter(d=>d.status===v).length,color:['#48baa7','#efa639','#ed4a71','#998bb0','#9271ca','#bf7942'][i]}))
 const next=plans.rows.filter(x=>x.enabled).map(x=>x.next_run||x.next_at||x.next).sort((a,b)=>a-b)[0]
 return <><ErrorBox error={devices.error||logs.error||jobs.error||plans.error}/><div className="hero"><img src={map} className="map" alt=""/><div><div className="row"><Activity/>{t('ネットワーク正常率','Devices up')} <small>ICMP</small></div><strong>{all.length?(100*up/all.length).toFixed(1)+'%':'—'}</strong>　<small>{all.length} {t('台を監視中','devices monitored')}</small><div className="bar">{stats.map(x=>x.count>0&&<i key={x.v} style={{flex:x.count,background:x.color}}/>)}</div><div className="row between wrap">{stats.map(x=><small key={x.v}><i className="dot" style={{background:x.color}}/>{x.v} <b>{x.count}</b></small>)}</div></div></div>
 <div className="metrics">{[Layers,HardDrive,CalendarDays].map((Icon,i)=><div className="card row" key={i}><span className="icon"><Icon/></span><div><small>{[t('実行中のジョブ','Active jobs'),t('ログ使用量','Log storage'),t('次回の取得','Next run')+' · JST'][i]}</small><b>{[edit?jobs.rows.filter(j=>j.status==='RUNNING').length:'—',size(logs.rows.reduce((n,l)=>n+l.size,0)),date(next)][i]}</b></div></div>)}</div>
 <div className="grid"><div className="card"><div className="row between"><h2>{t('最近のログ取得','Recent captures')}</h2><button className="flat" onClick={()=>go(3)}>{t('すべて表示','View all')} →</button></div><Grid columns={[t('機器','Device'),'JST',t('結果','Status')]} rows={logs.rows.slice(0,5).map(l=>[l.name,date(l.created_at),<Tag v={l.status}/>])}/></div>
 <div className="card"><div className="row between"><h2>{t('要確認のデバイス','Needs attention')}</h2><button className="flat" onClick={()=>go(1)}>{issues.length} →</button></div>{issues.slice(0,5).map(d=><div key={d.id} className="item row between"><div><b>{d.name}</b><br/><small>{d.host} · {d.site}</small></div><Tag v={d.status}/></div>)}</div></div></>
}
createRoot(document.getElementById('root')!).render(<QueryClientProvider client={query}><App/></QueryClientProvider>)

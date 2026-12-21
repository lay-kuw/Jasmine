import {ErrorBox,t,useRows,Row} from './core'
export function GroupPicker({groups,change,options}:{groups:string[],change:(xs:string[])=>void,options:ReturnType<typeof useRows>}){
 return <><ErrorBox error={options.error}/>{options.rows.length>0&&<details className="item"><summary>{t('宛先グループ','Address groups')} · {groups.length}</summary>
 {options.rows.map((g:Row)=><label key={g.id}><input type="checkbox" checked={groups.includes(g.id)} onChange={e=>change(e.target.checked?[...groups,g.id]:groups.filter(v=>v!==g.id))}/>{g.name} <small>{g.addresses.join(', ')}</small></label>)}
 </details>}</>
}
export const recipients=(rows:Row[],groups:string[])=>rows.filter(r=>groups.includes(r.id)).map(r=>r.name+' · '+r.addresses.join(', ')).join('\n')

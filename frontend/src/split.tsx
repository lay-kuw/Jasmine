import {useEffect,useRef} from 'react'
import * as monaco from 'monaco-editor/editor/editor.api.js'
import Worker from 'monaco-editor/editor/editor.worker.js?worker'
Object.assign(self,{MonacoEnvironment:{getWorker:()=>new Worker()}})
export default function Split({texts}:{texts:string[]}){
 const el=useRef<HTMLDivElement>(null)
 useEffect(()=>{
 const ed=monaco.editor.createDiffEditor(el.current!,{readOnly:true,automaticLayout:true,theme:document.body.classList.contains('dark')?'vs-dark':'vs',renderSideBySide:true,links:false})
 const [original,modified]=texts.map(x=>monaco.editor.createModel(x,'plaintext'))
 ed.setModel({original,modified})
 return()=>{ed.dispose();original.dispose();modified.dispose()}
 },[texts])
 return <div ref={el} style={{height:'58vh'}}/>
}

const fs=require('node:fs'),vm=require('node:vm'),cp=require('node:child_process')
const state=JSON.parse(cp.execFileSync('python3',['-c',`import hub,tempfile,json
with tempfile.TemporaryDirectory() as d:
 hub.DATA=hub.Path(d)
 print(json.dumps(hub.seed(100000)))`]))
const elements={}
const document={body:{classList:{toggle(){}}},documentElement:{},querySelectorAll:()=>[],querySelector:k=>elements[k]??={value:'',close(){}}}
vm.runInNewContext(fs.readFileSync('web/icons.js','utf8')+'\n'+fs.readFileSync('web/app.js','utf8').replace('boot().catch(error)','')+`
s=state
for(const lang of ['ja','en']){
 localStorage.lang=lang
 for(let i=0;i<9;i++){
  navigate(i)
  if(!$('section').innerHTML.includes(menu()[i])||$('section').innerHTML.includes('undefined'))throw Error(i)
 }
}
if(esc('<script>').includes('<'))throw Error('escape')
`,{document,localStorage:{},state,setInterval(){}})
console.log('18 renders OK')

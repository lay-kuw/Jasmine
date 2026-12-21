"""Single-user, loopback by default simulation. No outbound connections."""
import csv, difflib, hashlib, io, ipaddress, json, os, re, time, uuid, zipfile
from pathlib import Path
from http.server import BaseHTTPRequestHandler, HTTPServer

ROOT = Path(__file__).resolve().parent
DATA = ROOT / '.local'
OS = ['IOS-XE','NX-OS','FortiOS','IOS-XR','PAN-OS','IOS','ASA']
COMMANDS = {o:['show version','show interfaces','show logging'] for o in OS}
COMMANDS.update({'FortiOS':['get system status','get system interface'],
                 'PAN-OS':['show system info','show interface all']})

SCOPES={'FortiOS':'VDOM','PAN-OS':'VSYS','ASA':'Context'}

def scope_type(d):
    return SCOPES.get(d['os'],'VRF')

def uid():
    return uuid.uuid4().hex

def seed(now):
    s = dict(devices=[], logs=[], jobs=[], schedules=[], mail=[], audit=[], commands=COMMANDS, schema=1)
    for i in range(36):
        site = ['Tokyo','Osaka','Nagoya'][i//12]
        role = ['Core','Edge','Firewall','Access'][i%4]
        d = dict(id=uid(),name=f'{site[:3].upper()}-{role.upper()}-{i%12+1:02}',site=site,group=role,
                 host=f'192.0.2.{i+1}',os=OS[i%7],miss=3 if i==2 else int(i in (5,19)),seen=now)
        s['devices'].append(d)
        probe(d,now,0 if d['miss'] else 2)
    for i in range(12):
        d=s['devices'][i//2]
        capture(s,d,COMMANDS[d['os']],uid(),now-(i+1)*837)
    s['schedules']=[dict(id=uid(),targets=[s['devices'][0]['id']],cmd=['show version'],interval=86400,next=now+3600,enabled=True)]
    s['logs'].reverse()
    return s

def probe(d,now,received):
    d['miss']=0 if received else d['miss']+1
    d.update(seen=now,received=received,rtt=round(1+int(d['host'].split('.')[-1])%19*.41,1) if received else None,
             status='UP' if received==2 else 'DOWN' if d['miss']>=3 else 'DEGRADED')

def capture(s,d,cmd,job,now,stream=None,contexts=None):
    ident=uid()
    raw=f"Jasmine Hub | Simulation\nHostname: {d['name']}\nPlatform: {d['os']}\nJob: {job}\n".encode()
    offsets={}
    scopes=[scope_type(d)+' '+v for v in contexts or []]
    for scope in scopes or ['']:
        for c in cmd:
            key=f'{scope} / {c}' if scope else c
            raw+=f'--- COMMAND: {key} ---\n'.encode()
            output=(stream if stream is not None else
                    f"{d['os']}  Virtual appliance\nSystem uptime: {int(now)%10000} minutes\nSerial: LAB-{d['id'][:6]}\n" if c==COMMANDS[d['os']][0] else
                    f"Ethernet1/1  up  up\nEthernet1/2  up  up\nInput packets: {int(now)%99999}\n" if 'interface' in c else
                    "%LINK-3-UPDOWN: Interface Ethernet1/1, changed state to up\n").encode()
            if scope:
                output=(scope+'\n').encode()+output
            offsets[key]=[len(raw),len(output)]
            raw+=output
    raw+=b'--- RESULT: SUCCESS ---\n'
    atomic(DATA/(ident+'.log'),raw)
    s['logs'].insert(0,dict(id=ident,device=d['id'],name=d['name'],job=job,time=now,offsets=offsets,scopes=scopes,
                            size=len(raw),sha256=hashlib.sha256(raw).hexdigest(),status='SUCCESS'))

def atomic(path,raw):
    temp=path.with_suffix('.tmp')
    with temp.open('wb') as f:
        f.write(raw)
        f.flush()
        os.fsync(f.fileno())
    temp.replace(path)

def select(rows,ids):
    index={r['id']:r for r in rows}
    if not ids or len(set(ids))!=len(ids):
        raise ValueError
    return [index[i] for i in ids]

def plan(s,p):
    rows=select(s['devices'],p['targets'])
    cmd=p['cmd']
    if not cmd or len(set(cmd))!=len(cmd) or any(c not in COMMANDS[d['os']] for d in rows for c in cmd):
        raise ValueError
    contexts=p.get('contexts',{})
    if not isinstance(contexts,dict) or set(contexts)-set(p['targets']):
        raise ValueError
    for values in contexts.values():
        if not isinstance(values,list) or len(values)>16 or len(set(values))!=len(values):
            raise ValueError
        if any(not isinstance(v,str) or not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.:-]{0,62}',v) for v in values):
            raise ValueError
    return dict(targets=list(p['targets']),cmd=list(cmd),contexts={k:list(v) for k,v in contexts.items()})

def enqueue(s,p,now):
    s['jobs'].insert(0,dict(**plan(s,p),id=uid(),time=now,done=0,status='RUNNING',schedule=p.get('id')))

def tick(s,now):
    changed=False
    for d in s['devices']:
        if now-d['seen']>=60:
            probe(d,now,d['received'])
            changed=True
    for a in s['schedules']:
        if a['enabled'] and now>=a['next']:
            if not any(j['schedule']==a['id'] and j['status']=='RUNNING' for j in s['jobs']):
                enqueue(s,a,now)
            a['next']=now+a['interval']
            changed=True
    for j in s['jobs'][::-1]:
        if j['status']=='RUNNING' and now-j['time']>=2:
            d=select(s['devices'],[j['targets'][j['done']]])[0]
            capture(s,d,j['cmd'],j['id'],now,contexts=j.get('contexts',{}).get(d['id']))
            j['done']+=1
            if j['done']==len(j['targets']):
                j['status']='SUCCESS'
            return True
    return changed

def read(r,cmd=''):
    raw=(DATA/(r['id']+'.log')).read_bytes()
    if hashlib.sha256(raw).hexdigest()!=r['sha256']:
        raise ValueError
    if cmd:
        if cmd not in r['offsets']:
            return '[NOT CAPTURED]'
        start,n=r['offsets'][cmd]
        raw=raw[start:start+n]
    return raw.decode()

def execute(s,p,now):
    op=p['op']
    ids=p.get('ids',[])
    if op in ('capture','schedule') and set(p)-{'op','targets','cmd','interval','contexts'}:
        raise ValueError
    if op=='state':
        return s
    if op=='add':
        for row in p['rows']:
            host=str(ipaddress.IPv4Address(row['host']))
            if row['os'] not in COMMANDS or any(d['host']==host for d in s['devices']) or any(
                not re.fullmatch(r'[\w][\w .-]{0,47}',row[k]) for k in ('name','site','group')):
                raise ValueError
            s['devices'].append(dict(id=uid(),host=host,seen=now,miss=0,status='UNKNOWN',received=2,
                                      **{k:row[k] for k in ('name','site','group','os')}))
        if len(s['devices'])>300:
            raise ValueError
    elif op=='ping':
        for d in select(s['devices'],ids):
            if p['received'] not in (0,1,2):
                raise ValueError
            probe(d,now,p['received'])
    elif op=='capture':
        enqueue(s,plan(s,p),now)
    elif op=='cancel':
        for j in select(s['jobs'],ids):
            if j['status']=='RUNNING':
                j['status']='CANCELLED'
    elif op=='schedule':
        interval=int(p['interval'])
        if interval not in (60,3600,86400,604800):
            raise ValueError
        s['schedules'].append(dict(**plan(s,p),interval=interval,id=uid(),enabled=True,next=now+interval))
    elif op=='toggle':
        for a in select(s['schedules'],ids):
            a.update(enabled=not a['enabled'],next=now+a['interval'])
    elif op=='monitor':
        d,=select(s['devices'],ids)
        if d['os'] not in OS[:1]+['IOS']:
            raise ValueError
        capture(s,d,['Termon'],uid(),now,p['text'])
    elif op=='diff':
        a,b=([read(r,p.get('cmd','')) for r in select(s['logs'],ids)] if ids else p['files'])
        if max(len(a),len(b))>200000 or max(a.count('\n'),b.count('\n'))>4000:
            raise ValueError
        def lines(t):
            return [' '.join(x.split()) if p.get('spaces') else x for x in t.splitlines()]
        return '\n'.join(difflib.unified_diff(lines(a),lines(b),'A','B',lineterm=''))
    else:
        logs=select(s['logs'],ids)
        if op=='view':
            return read(logs[0])
        if op=='zip':
            buf=io.BytesIO()
            with zipfile.ZipFile(buf,'w',zipfile.ZIP_DEFLATED) as z:
                z.writestr('manifest.json',json.dumps(logs))
                z.writestr('summary.csv','device,id,status\n'+''.join(f"{r['name']},{r['id']},SUCCESS\n" for r in logs))
                for r in logs:
                    z.writestr(r['name']+'-'+r['id']+'.log',read(r))
            return buf.getvalue()
        if op=='mail' and re.fullmatch(r'[\w.+-]+@[\w.-]+',p['to']):
            s['mail'].insert(0,dict(to=p['to'],ids=ids,time=now,size=sum(r['size'] for r in logs)))
        elif op=='delete':
            s['logs']=[r for r in s['logs'] if r not in logs]
        else:
            raise ValueError
    s['audit'].insert(0,dict(time=now,action=op,ids=ids or p.get('targets',[])))
    return s

class Hub(HTTPServer):
    allowed_client = None

    def verify_request(self, request, client_address):
        return self.allowed_client is None or client_address[0] == self.allowed_client

    def service_actions(self):
        s=json.loads(self.path.read_bytes())
        if tick(s,time.time()):
            atomic(self.path,json.dumps(s).encode())

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def send(self,data,mime):
        self.send_response(getattr(self,'status',200))
        self.send_header('Content-Type',mime)
        self.send_header('Cache-Control','no-store')
        self.send_header('Content-Security-Policy',"default-src 'self'; frame-ancestors 'none'; style-src 'self' 'unsafe-inline'")
        self.send_header('Content-Length',str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        name='index.html' if self.path=='/' else self.path[1:]
        if name not in ('index.html','app.js','icons.js','style.css'):
            return self.send_error(404)
        self.send((ROOT/'web'/name).read_bytes(),{'js':'text/javascript','css':'text/css','html':'text/html'}[name.split('.')[-1]]+'; charset=utf-8')

    def do_POST(self):
        host=getattr(self.server,'server_name_ip','127.0.0.1')+':'+str(self.server.server_port)
        if self.path!='/api' or self.headers.get('Host')!=host or self.headers.get('Origin')!='http://'+host or self.headers.get('Content-Type')!='application/json':
            return self.send_error(403)
        try:
            n=int(self.headers['Content-Length'])
            if not 0<n<=1048576:
                raise ValueError
            p=json.loads(self.rfile.read(n))
            s=json.loads(self.server.path.read_bytes())
            before=len(s['audit'])
            result=execute(s,p,time.time())
            if p['op']=='capture':
                self.status=202
            if len(s['audit'])!=before:
                atomic(self.server.path,json.dumps(s).encode())
                if p['op']=='delete':
                    for i in p['ids']:
                        (DATA/(i+'.log')).unlink(missing_ok=True)
        except (ValueError,KeyError,TypeError,AttributeError,IndexError,OSError):
            return self.send_error(400)
        self.send(result,'application/zip') if isinstance(result,bytes) else self.send(json.dumps(result).encode(),'application/json')

if __name__=='__main__':
    os.umask(0o077)
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument('--open',action='store_true')
    parser.add_argument('--lan',nargs=2,type=ipaddress.IPv4Address,metavar=('BIND','CLIENT'))
    args=parser.parse_args()
    bind,client=map(str,args.lan) if args.lan else ('127.0.0.1',None)
    if args.lan and not all(a.is_private and not a.is_unspecified for a in args.lan):
        parser.error('Private addresses required')
    server=Hub((bind,8765),Handler)
    server.allowed_client=client
    server.server_name_ip=bind
    DATA.mkdir(exist_ok=True)
    server.path=DATA/'state.json'
    if not server.path.exists():
        atomic(server.path,json.dumps(seed(time.time())).encode())
    print(f'http://{bind}:8765')
    if args.open:
        import webbrowser
        webbrowser.open(f'http://{bind}:8765/')
    try:
        server.serve_forever(1)
    except KeyboardInterrupt:
        server.server_close()

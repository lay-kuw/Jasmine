import io,json,tempfile,unittest,zipfile
from pathlib import Path
from types import SimpleNamespace
import hub

class Tests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        original=hub.DATA
        self.addCleanup(setattr,hub,'DATA',original)
        hub.DATA=Path(tmp.name)
        self.s=hub.seed(100000)
        self.d=self.s['devices'][0]
        self.p=dict(targets=[self.d['id']],cmd=['show version'])

    def call(self,op,**p):
        return hub.execute(self.s,dict(op=op,**p),100000)

    def test_ping(self):
        for n,status in zip([0,0,0,1,2],['DEGRADED','DEGRADED','DOWN','DEGRADED','UP']):
            self.call('ping',ids=self.p['targets'],received=n)
            self.assertEqual(self.d['status'],status)

    def test_capture(self):
        self.call('capture',**self.p)
        self.p['cmd'][0]='invalid'
        hub.tick(self.s,100003)
        self.assertIn('uptime',hub.read(self.s['logs'][0],'show version'))
        with self.assertRaises(ValueError):
            self.call('capture',**self.p)

    def test_contexts(self):
        for os,kind in [('IOS-XE','VRF'),('FortiOS','VDOM'),('PAN-OS','VSYS'),('ASA','Context')]:
            d=next(x for x in self.s['devices'] if x['os']==os)
            cmd=hub.COMMANDS[os][0]
            names=['blue','red']
            self.call('capture',targets=[d['id']],cmd=[cmd],contexts={d['id']:names})
            names.clear()
            hub.tick(self.s,100004)
            log=self.s['logs'][0]
            self.assertEqual(log['scopes'],[kind+' blue',kind+' red'])
            self.assertIn(kind+' red',hub.read(log,kind+' red / '+cmd))
            self.assertNotIn('blue',hub.read(log,kind+' red / '+cmd))

    def test_invalid_contexts(self):
        for values in [['bad;cmd'],['a','a'],[''],['<x>'],[str(i) for i in range(17)]]:
            with self.assertRaises(ValueError):
                self.call('capture',**self.p,contexts={self.d['id']:values})

    def test_scheduled_context(self):
        self.call('schedule',**self.p,interval=60,contexts={self.d['id']:['blue']})
        hub.tick(self.s,100060)
        hub.tick(self.s,100063)
        self.assertEqual(self.s['logs'][0]['scopes'],['VRF blue'])

    def test_cancel(self):
        self.call('capture',**self.p)
        self.call('cancel',ids=[self.s['jobs'][0]['id']])
        hub.tick(self.s,100004)
        self.assertEqual(len(self.s['logs']),12)

    def test_schedule(self):
        self.call('schedule',interval=60,**self.p)
        hub.tick(self.s,100600)
        hub.tick(self.s,100601)
        self.assertEqual(len(self.s['jobs']),1)

    def test_unicode(self):
        self.call('monitor',ids=self.p['targets'],text='接続完了\n')
        self.assertEqual(hub.read(self.s['logs'][0],'Termon'),'接続完了\n')

    def test_archive(self):
        ids=[r['id'] for r in self.s['logs'][:2]]
        with zipfile.ZipFile(io.BytesIO(self.call('zip',ids=ids))) as z:
            self.assertEqual(len(z.namelist()),4)
            self.assertIsNone(z.testzip())

    def test_diff(self):
        self.assertIn('+b',self.call('diff',files=['a','b']))
        self.assertEqual('',self.call('diff',files=['a  b','a b'],spaces=True))

    def test_http(self):
        path=hub.DATA/'state.json'
        hub.atomic(path,json.dumps(self.s).encode())
        server=SimpleNamespace(path=path,server_port=8765)
        def request(origin,p):
            body=json.dumps(p).encode()
            raw=f'POST /api HTTP/1.0\r\nHost: 127.0.0.1:8765\r\nOrigin: {origin}\r\nContent-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n'.encode()+body
            out=io.BytesIO()
            hub.Handler(SimpleNamespace(makefile=lambda *a:io.BytesIO(raw),sendall=out.write),('',0),server)
            return out.getvalue()
        self.assertIn(b'403',request('bad',dict(op='state')))
        ident=self.s['logs'][0]['id']
        self.assertIn(b'200 OK',request('http://127.0.0.1:8765',dict(op='delete',ids=[ident])))
        self.assertFalse((hub.DATA/(ident+'.log')).exists())
        self.assertEqual(json.loads(path.read_bytes())['audit'][0]['action'],'delete')

    def test_raw_cli(self):
        with self.assertRaises(ValueError):
            self.call('capture',cli='invalid',**self.p)

    def test_order(self):
        logs=self.s['logs']
        self.assertEqual(logs[0]['device'],logs[1]['device'])
        self.assertGreater(logs[0]['time'],logs[1]['time'])

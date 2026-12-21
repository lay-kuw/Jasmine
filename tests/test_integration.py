"""Run with scripts/integration.sh in a disposable subprocess, never a production DB."""
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path


def stop(proc):
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(8)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def wait(check,seconds=15):
    end = time.monotonic()+seconds
    while time.monotonic()<end:
        if check():
            return
        time.sleep(.2)
    raise AssertionError('Timeout waiting for '+str(check))


def run():
    import pgserver, redislite, redis, psycopg
    with ExitStack() as stack:
        temp = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        # Restrict subprocess tests to local Redis, Unix sockets and ASGI requests.
        (temp/'sitecustomize.py').write_text("""
import sys
def restrict(event,args):
    if event=='socket.connect' and isinstance(args[1], tuple) and args[1][0] not in ('127.0.0.1','::1'):
        raise PermissionError('External traffic blocked')
    if event=='subprocess.Popen' and str(args[0]).endswith(('ping','ssh')):
        raise PermissionError('Real probes blocked')
sys.addaudithook(restrict)
""")
        os.environ['PYTHONPATH']=str(temp)+os.pathsep+str(Path.cwd())
        exec((temp/'sitecustomize.py').read_text(),{})
        pg = pgserver.get_server(temp/'pg')
        stack.callback(pg.cleanup)
        uri = pg.get_uri()
        with socket.socket() as sock:
            sock.bind(('127.0.0.1',0))
            port = str(sock.getsockname()[1])
        redis_url = 'redis://:'+secrets.token_hex(20)+'@127.0.0.1:'+port+'/0'
        (temp/'redis.conf').write_text('bind 127.0.0.1\nport '+port+'\nrequirepass '+redis_url.split(':')[2].split('@')[0]+'\n')
        store = redis.Redis.from_url(redis_url,socket_connect_timeout=.5)
        def start_redis():
            proc = subprocess.Popen([redislite.__redis_executable__,str(temp/'redis.conf')],cwd=temp,stdout=subprocess.DEVNULL)
            stack.callback(stop,proc)
            def ready():
                assert proc.poll() is None
                try:
                    return store.ping()
                except redis.ConnectionError:
                    return False
            wait(ready)
            return proc
        red = start_redis()
        os.environ.update(DATABASE_URL=uri.replace('postgresql:','postgresql+psycopg:'),REDIS_URL=redis_url,
                          JASMINE_DATA=str(temp/'data'),JASMINE_KEY=str(temp/'key'),JASMINE_ADMIN_IPS='testclient',
                          JASMINE_ORIGIN='https://testserver',JASMINE_CIDRS='192.0.2.0/24,198.51.100.0/24',
                          JASMINE_SERVERS='')
        subprocess.run([sys.executable,'-m','alembic','upgrade','head'],check=True)
        from backend import db
        password = secrets.token_urlsafe(30)
        db.init(password)
        stack.callback(db.engine.dispose)
        with db.DB() as session:
            assert session.query(db.User).count()==1
        print('PostgreSQL migration, bootstrap and Redis ready')
        def restore_check(expected):
            binaries = pgserver._commands.POSTGRES_BIN_PATH
            backup = temp/'dump.sql'
            subprocess.run([binaries/'pg_dump','-f',backup,uri],check=True)
            with psycopg.connect(uri,autocommit=True) as conn:
                conn.execute('CREATE DATABASE restored')
            restored=pg.get_uri(database='restored')
            subprocess.run([binaries/'psql','-q','-v','ON_ERROR_STOP=1','-f',backup,restored],check=True,stdout=subprocess.DEVNULL)
            with psycopg.connect(restored) as conn:
                assert conn.execute('SELECT count(*) FROM devices').fetchone()[0]==expected
            print('Database backup and restore verified')
        rows = [dict(name=f'r{i}',host=('192.0.2.' if i<150 else '198.51.100.')+str(i%150+1),
                     os='IOS',group='default',site='test',ping_enabled=False) for i in range(300)]
        if '--domain' in sys.argv:
            from backend import domain as domain
            from fastapi import HTTPException
            from sqlalchemy.exc import OperationalError
            with db.DB.begin() as session:
                devices = [domain.device(session,row) for row in rows]
                session.add_all(devices)
                session.flush()
                operator=db.User(roles=['Operator'],groups=['other'])
                try:
                    domain.target(session,operator,devices[0].id)
                except HTTPException as exc:
                    assert exc.status_code==404
                else:
                    raise AssertionError('Device group authorization missing')
                admin=session.query(db.User).first()
                version=db.resource(session,'commands','IOS/version')
                plan=domain.plan(session,admin,dict(device_ids=[d.id for d in devices],
                                                     include_command_version_ids=[version.id]))
                run=domain.create(session,admin,'jobs',plan,'test-key')
                session.flush()
                assert domain.create(session,admin,'jobs',plan,'test-key').id==run.id
                assert session.query(db.Record).filter_by(kind='task').count()==300
            def list_devices(_):
                started=time.monotonic()
                with db.DB() as session:
                    assert len([domain.device_view(d) for d in session.query(db.Device)])==300
                return time.monotonic()-started
            with ThreadPoolExecutor(max_workers=20) as pool:
                elapsed=sorted(pool.map(list_devices,range(60)))
            print('Domain model 300 devices 20 threads p95 %.3fs'%elapsed[56])
            restore_check(300)
            stop(red)
            try:
                store.ping()
            except redis.ConnectionError:
                pass
            else:
                raise AssertionError('Redis should be stopped')
            start_redis()
            pg.cleanup()
            try:
                list_devices(0)
            except OperationalError:
                pass
            else:
                raise AssertionError('PostgreSQL should be stopped')
            pg=pgserver.get_server(temp/'pg')
            stack.callback(pg.cleanup)
            list_devices(0)
            print('Redis/PostgreSQL outage and recovery OK')
            return
        if '--db-only' in sys.argv:
            restore_check(0)
            return
        from fastapi.testclient import TestClient
        from backend.api import app
        prefix = '/api/v1/'
        origin = os.environ['JASMINE_ORIGIN']
        client = stack.enter_context(TestClient(app,base_url=origin,headers={'Origin':origin},raise_server_exceptions=False))
        def request(method,path,**kwargs):
            res = client.request(method,prefix+path,**kwargs)
            assert 200<=res.status_code<300,(method,path,res.status_code,res.text[:300])
            return res.json()
        assert client.get(prefix+'devices').status_code==401
        login = request('POST','auth/login',json=dict(username='admin',password=password,provider='local'))
        assert client.post(prefix+'devices/import',json={}).status_code==403
        client.headers['X-CSRF-Token']=login['csrf']
        assert client.post(prefix+'devices/import',json={},headers={'Origin':'https://invalid.invalid'}).status_code==403
        request('POST','devices/import',json=dict(rows=rows,preview=False))
        def fetch(_):
            started = time.monotonic()
            result = request('GET','devices?page_size=300')
            assert result['total']==300 and len(result['items'])==300
            return time.monotonic()-started
        with ThreadPoolExecutor(max_workers=10) as pool:
            times = sorted(pool.map(fetch,range(40)))
        print('300 devices, 40 requests, concurrency 10, p95 %.3f s'%times[37])
        assert times[37]<2
        command = next(c for c in request('GET','commands?page_size=300')['items'] if c['name']=='IOS/version')
        device = request('GET','devices')['items'][0]
        from backend import services
        spec=dict(device_ids=[device['id']],include_command_version_ids=[command['id']])
        assert client.post(prefix+'jobs',json=spec|dict(cli='not registered')).status_code==422
        sched=request('POST','schedules',json=spec|dict(interval=60,name='demo'))
        assert sched['enabled']
        assert not request('PATCH','schedules/'+sched['id'],json={'enabled':False})['enabled']
        request('DELETE','schedules/'+sched['id'])
        with db.DB.begin() as session:
            user=session.query(db.User).filter_by(username='admin').one()
            viewer=db.User(username='review',password=user.password,roles=['Viewer'],groups=['other'])
            session.add(viewer)
            rec=db.Record(id=db.uid(),kind='jobs',owner=user.id,status='SUCCESS',data=spec,result={})
            session.add(rec)
            session.flush()
            meta=services.save(db.LOG,device,rec.id,{'version':'password secret_value'})
            session.add(db.Artifact(id=meta['id'],device=device['id'],job=rec.id,meta=meta,sensitive=True))
        artifact='artifacts/'+meta['id']
        assert request('GET','captures')['total']==1
        assert 'secret_value' not in request('GET',artifact)['text']
        assert client.post(prefix+'archives',json={'artifact_ids':[meta['id']]}).status_code==403
        assert client.post(prefix+'mail-jobs',json={'artifact_ids':[meta['id']],'recipients':['test@example.invalid']}).status_code==403
        result=request('POST','diffs',json=dict(files=['a','<b>']))
        assert '&lt;b&gt;' in result['html']
        with TestClient(app,base_url=origin,headers={'Origin':origin}) as other:
            response=other.post(prefix+'auth/login',json=dict(username='review',password=password,provider='local'))
            other.headers['X-CSRF-Token']=response.json()['csrf']
            assert other.get(prefix+'devices').json()['total']==0
            assert other.get(prefix+'captures').json()['total']==0
            assert other.get(prefix+artifact).status_code==404
            assert other.post(prefix+'jobs',json=spec).status_code==403
            assert other.post(prefix+'auth/logout',json={}).status_code==200
            assert other.get(prefix+'devices').status_code==401
        with services.hold(db.LOG,[meta]):
            assert client.delete(prefix+artifact).status_code==409
        request('DELETE',artifact)
        assert request('GET','captures')['total']==0
        print('Scheduling, masks, cross-group restrictions, delete lock and logout verified')
        if "--api-only" in sys.argv:
            restore_check(300)
            return
        def spawn(*args):
            proc = subprocess.Popen([sys.executable,'-m',*args],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            stack.callback(stop,proc)
            return proc
        def worker():
            return spawn('celery','-A','backend.worker:celery','worker','-Q','capture,mail,ping','--pool=solo',
                         '--without-mingle','--without-gossip','--without-heartbeat')
        job = dict(device_ids=[device['id']],include_command_version_ids=[command['id']])
        def submit():
            key=secrets.token_hex(16)
            args=dict(json=job,headers={'Idempotency-Key':key})
            ident=request('POST','jobs',**args)['id']
            assert request('POST','jobs',**args)['id']==ident
            return ident
        schedule=spawn('backend.scheduler')
        task=worker()
        ident=submit()
        def finished():
            assert task.poll() is None and schedule.poll() is None
            status=request('GET','jobs/'+ident)['status']
            assert status!='SUCCESS'
            return status=='FAILED'
        wait(finished,30)
        print('Celery job rejected missing connection credentials')
        stop(task)
        ident=submit()
        stop(red)
        time.sleep(1)
        red=start_redis()
        task=worker()
        wait(finished,40)
        print('Redis and worker restart, job recovered')
        stop(task)
        # Only the external appliance transport is replaced. Broker, worker and DB are real.
        (temp/'simulated_worker.py').write_text("""
from backend.worker import celery
from backend import drivers
import time
def fake_probe(*args,**kw):
    return dict(sent=2,received=2,rtt=1.5,time=time.time(),origin='simulation')
drivers.probe=fake_probe
class Simulated:
    def __init__(self,device,cidrs): self.host=device.target.host
    def __enter__(self): return self
    def __exit__(self,*_): pass
    def execute_registered(self,code,context,cancelled):
        assert code=='version' and context is None and not cancelled()
        time.sleep(.15)
        return 'Simulated version for '+self.host
drivers.Driver=Simulated
celery.worker_main(['worker','-Q','capture,ping','--pool=threads','--concurrency=20',
                    '--without-mingle','--without-gossip','--without-heartbeat'])
""")
        task=spawn('simulated_worker')
        credential=request('POST','credentials',json={'username':'test','password':password,'name':'mock'})
        assert 'password' not in credential
        targets=[x['id'] for x in request('GET','devices')['items'][:20]]
        for target in targets:
            request('PATCH','devices/'+target,json=dict(credential_id=credential['id']))
        job['device_ids']=targets
        from unittest.mock import patch
        class Monitor:
            def __init__(self,*a):pass
            def __enter__(self):return self
            def __exit__(self,*a):pass
            def start_monitor(self,stop):
                while not stop.is_set():
                    yield 'test message'
                    stop.wait(1)
        from backend import terminal
        stack.enter_context(patch('backend.drivers.Driver',Monitor))
        sessions=[]
        for target in targets:
            r=request('POST','terminal-sessions',json=dict(device_id=target,save=False))
            sessions.append(r['id'])
            ws=stack.enter_context(client.websocket_connect('wss://testserver/ws/terminal/'+r['id'],headers={'Origin':origin}))
            assert ws.receive_json()['text']=='test message'
        assert len(terminal.active)==20
        assert client.post(prefix+'terminal-sessions',json=dict(device_id=targets[0],save=False)).status_code==409
        with db.DB.begin() as session:
            for i,d in enumerate(session.query(db.Device)):
                d.data=d.data|{'ping_enabled':True}
                d.next_ping=time.time()+i/30
        ident=submit()
        with ThreadPoolExecutor(max_workers=10) as pool:
            perf=sorted(pool.map(fetch,range(40)))
        print('20 live mock terminals and capture queue, 10 readers, list p95 %.3fs'%perf[37])
        assert perf[37]<2
        def captured():
            assert task.poll() is None
            result=request('GET','jobs/'+ident)
            if result['status'] not in ('PENDING','RUNNING'):
                assert result['status']=='SUCCESS',str(result.get('results'))[:250]
                return True
        wait(captured,30)
        logs=request('GET','captures')['items']
        assert len(logs)==20 and set(m['device_id'] for m in logs)==set(targets)
        ids=[m['id'] for m in logs]
        assert 'Simulated version' in request('GET','artifacts/'+ids[0])['text']
        archive=client.post(prefix+'archives',json={'artifact_ids':ids})
        import io,zipfile
        with zipfile.ZipFile(io.BytesIO(archive.content)) as z:
            assert len(z.namelist())==22 and not z.testzip()
        assert request('POST','diffs',json={'artifact_ids':ids[:2],'command':'show version'})['text']
        diff=request('POST','diffs',json={'artifact_ids':ids[:2],'command':'show version','async':True})
        def compared():
            result=request('GET','diffs/'+diff['id'])
            if result['status'] in ('RUNNING','PENDING'):return False
            assert result['status']=='SUCCESS' and 'Simulated version' in result['text'] and 'sealed' not in result, result['status']
            return True
        wait(compared,25)
        print('Async comparison completed')
        def complete():
            return all(d['status']=='UP' for d in request('GET','devices?page_size=300')['items'])
        wait(complete,50)
        for ident in sessions:request('POST','terminal-sessions/'+ident+'/stop',json={})
        wait(lambda:not terminal.active,10)
        print('20 simulated appliances, 20 Celery threads, 300 mock pings, capture, archive, diff and Termon verified')
        restore_check(300)
        stop(schedule)
        stop(task)
        pg.cleanup()
        assert client.get(prefix+'devices').status_code==503
        pg=pgserver.get_server(temp/'pg')
        stack.callback(pg.cleanup)
        fetch(0)
        print('Database outage and recovery verified')


if __name__=='__main__':
    run()

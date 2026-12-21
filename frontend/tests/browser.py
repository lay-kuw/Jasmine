import tempfile,os,sys,subprocess,secrets,socket,threading,time
from pathlib import Path

import uvicorn
from fastapi.staticfiles import StaticFiles

base=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(base.parent))
with tempfile.TemporaryDirectory() as tmp, socket.socket() as sock:
 sock.bind(('127.0.0.1',0))
 origin=f'http://127.0.0.1:{sock.getsockname()[1]}'
 password=secrets.token_urlsafe(32)
 os.environ.update(JASMINE_DATA=tmp,JASMINE_ORIGIN=origin,DATABASE_URL='sqlite:///'+tmp+'/browser.db',JASMINE_KEY=tmp+'/key',JASMINE_ADMIN_IPS='127.0.0.1',JASMINE_CIDRS='')
 from backend.api import app
 from backend.db import init,Base,engine
 Base.metadata.create_all(engine)
 init(password)
 from backend import db,services,domain
 with db.DB.begin() as session:
  admin=session.query(db.User).one()
  device=domain.device(session,dict(name="Restricted",os="IOS",host="test.invalid",enabled=False))
  session.add(device)
  job=db.Record(id=db.uid(),kind="jobs",data={"device_ids":[device.id]},owner=admin.id,status="SUCCESS")
  session.add(job)
  session.flush()
  meta=services.save(db.LOG,device.data|{"id":device.id},job.id,{"version":"password sample-value"})
  session.add(db.Artifact(id=meta["id"],device=device.id,job=job.id,meta=meta,sensitive=True))
  for index in range(2):
   job=db.Record(id=db.uid(),kind='jobs',data={'device_ids':[device.id]},owner=admin.id,status='SUCCESS')
   session.add(job)
   session.flush()
   meta=services.save(db.LOG,device.data|{'id':device.id,'name':'Lab-archive'},job.id,{'version':'Version '+str(index)})
   session.add(db.Artifact(id=meta['id'],device=device.id,job=job.id,meta=meta))
 from backend.worker import execute
 quit_jobs=threading.Event()
 def run_local_jobs():
  while not quit_jobs.wait(.1):
   with db.DB() as session:
    ids=[r.id for r in session.query(db.Record).filter_by(status='PENDING') if r.kind in ('diffs','archives')]
   for id in ids:execute.run(id)
 jobs=threading.Thread(target=run_local_jobs,daemon=True)
 jobs.start()
 app.mount('/',StaticFiles(directory=base/'dist',html=True))
 server=uvicorn.Server(uvicorn.Config(app,log_level='error'))
 worker=threading.Thread(target=server.run,kwargs={'sockets':[sock]},daemon=True)
 worker.start()
 try:
  for _ in range(100):
   if server.started:break
   time.sleep(.05)
  assert server.started
  subprocess.run(['node',str(base/'tests/browser.mjs')],env=dict(os.environ,TEST_LOGIN=password),check=True)
 finally:
  quit_jobs.set()
  jobs.join(timeout=3)
  server.should_exit=True
  worker.join(timeout=5)

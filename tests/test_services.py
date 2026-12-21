import io
import secrets
import smtplib
import tempfile
import unittest
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from backend import services as svc


class Services(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.device = dict(id='router', name='=exam/ple', os='IOS-XE')
        self.mail = dict(host='smtp.example.invalid',sender='hub@example.invalid',
                         allowed=['example.invalid'],tls='starttls')
        self.recipient = ['test@example.invalid']

    def log(self,key='job',text='テスト\r\n  test\n'):
        return svc.save(self.root,self.device,key,{'blue / version':text,'other':''})

    def test_exact_offset(self):
        meta = self.log()
        self.assertEqual(svc.read(self.root,meta,'blue / version'),'テスト\r\n  test\n')
        self.assertEqual(svc.read(self.root,meta,'other'),'')
        self.assertEqual(svc.read(self.root,meta,'missing'),'[NOT CAPTURED]')
        with self.assertRaises(FileExistsError):
            self.log(text='replacement')
        with self.assertRaises(ValueError):
            self.log('../x')
        with self.assertRaises(ValueError):
            svc.read(self.root,dict(meta,path='../outside.log.gz'))
        self.assertEqual(list((self.root/'tmp').iterdir()),[])

    def test_termon(self):
        meta = svc.save(self.root,self.device,'session',[dict(key='Termon',text=b'\xff')],termon=True)
        self.assertEqual(meta['status'],'PARTIAL')
        self.assertIn('DECODE_ERROR',meta['commands'][0]['error'])
        self.assertTrue(meta['path'].startswith('termon/'))

    def test_integrity(self):
        meta = self.log()
        (self.root/meta['path']).write_bytes(b'broken')
        with self.assertRaises(ValueError):
            svc.read(self.root,meta)

    def test_zip(self):
        meta = self.log()
        with zipfile.ZipFile(io.BytesIO(svc.archive(self.root,[meta]))) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(len(z.namelist()),3)
            self.assertNotIn(b'=exam',z.read('summary.csv'))
            self.assertIn('manifest.json',z.namelist())
        with svc.hold(self.root,[meta]):
            self.assertFalse(svc.delete(self.root,meta))
        self.assertTrue(svc.delete(self.root,meta))

    def test_capacity(self):
        for pct,state in [(70,'NOTICE'),(85,'WARNING'),(95,'BLOCKED')]:
            with patch('shutil.disk_usage',return_value=(100,pct,100-pct)):
                self.assertEqual(svc.capacity(self.root)['level'],state)
                if pct==95:
                    with self.assertRaises(OSError):
                        self.log()
        with patch('backend.services.storage.MAX_SIZE',512):
            meta = self.log(text='あ'*500)
            self.assertTrue(meta['truncated'])
            self.assertIn('[PARTIAL]',svc.read(self.root,meta,'blue / version'))

    def test_diff(self):
        result = svc.diff('a\nx\n','b\n<script>\n',exclude='^x')
        self.assertEqual(result['counts'],[1,0])
        self.assertIn('&lt;script&gt;',result['html'])
        self.assertNotIn('<script>',result['html'])
        self.assertEqual('',svc.diff('packets: 1','packets: 2',counters=True)['text'])
        self.assertEqual('',svc.diff('01:02:03','01:02:04',timestamps=True)['text'])
        self.assertIn('No newline',svc.diff('x','x\n')['text'])
        with self.assertRaises(ValueError):
            svc.diff('','',exclude='[')
        self.assertNotIn('leak',svc.mask('username admin secret 7 leak\npassword leak\n'))

    def test_next_run(self):
        start = datetime(2026,1,2,tzinfo=timezone.utc).timestamp()
        self.assertEqual(svc.next_run({'interval':60},start),start+60)
        for spec in [dict(cron='0 10 * * *'),dict(frequency='daily',time='10:00'),
                     dict(frequency='weekly',time='10:00',weekday=5),dict(frequency='monthly',time='10:00',day=2)]:
            self.assertEqual(svc.next_run(spec,start),start+3600)
        with self.assertRaises(ValueError):
            svc.next_run({'interval':-1},start)

    @patch('smtplib.SMTP')
    def test_mail(self,client):
        conn = client.return_value
        logs = [self.log(str(i),secrets.token_hex(4000)) for i in range(2)]
        def send(**kw):
            return svc.send_mail(self.mail,self.root,logs,self.recipient,**kw)
        self.mail['max_bytes']=2500
        self.assertEqual(send()['status'],'NEEDS_ACTION')
        self.assertEqual(send(policy='split')['status'],'NEEDS_ACTION')
        client.assert_not_called()
        self.mail['max_bytes']=11000
        conn.sendmail.return_value={}
        self.assertEqual(send()['status'],'NEEDS_ACTION')
        result = send(policy='split')
        self.assertEqual(result['status'],'ACCEPTED')
        self.assertEqual(len(result['parts']),2)
        self.assertTrue(all(p['size']<=11000 for p in result['parts']))
        self.assertTrue(conn.starttls.called)
        conn.sendmail.side_effect=smtplib.SMTPServerDisconnected('unknown')
        self.assertEqual(send(policy='summary')['status'],'UNKNOWN')
        conn.sendmail.side_effect=smtplib.SMTPRecipientsRefused({})
        self.assertEqual(send(policy='summary')['status'],'FAILED')
        self.assertEqual(send(policy='cancel')['status'],'CANCELLED')
        with self.assertRaises(ValueError):
            send(cc=['a@other.invalid'])
        with self.assertRaises(ValueError):
            send(subject='x\nBcc: a@example.invalid')
        self.mail.update(tls='plain',username='user')
        with self.assertRaises(ValueError):
            send()

    def test_storage_check(self):
        import os
        meta = self.log()
        orphan = self.log('orphan')
        self.assertEqual(svc.inspect_storage(self.root,[meta],True)['orphan'],[orphan['path']])
        svc.delete(self.root,meta)
        self.assertEqual(svc.inspect_storage(self.root,[meta])['missing'],[meta['id']])
        old = self.root/'tmp'/'old.tmp'
        old.touch()
        os.utime(old,(0,0))
        (self.root/'tmp'/'recent.tmp').touch()
        self.assertEqual(svc.cleanup_tmp(self.root),1)
        self.assertIn('test',svc.read(self.root,orphan))

    def test_download_link(self):
        from cryptography.fernet import Fernet
        cipher=Fernet(Fernet.generate_key())
        ids=[secrets.token_hex(16) for _ in range(300)]
        url=svc.issue_link(cipher,'https://hub.example.invalid/',ids,ttl=30)
        self.assertTrue(url.startswith('https://hub.example.invalid/api/v1/downloads/'))
        self.assertLess(len(url),7200)
        token=url.rsplit('/',1)[-1]
        self.assertEqual(ids,svc.verify_link(cipher,token))
        with self.assertRaises(ValueError):
            svc.verify_link(cipher,cipher.encrypt(b'{}').decode())
        with self.assertRaises(ValueError):
            svc.issue_link(cipher,'http://hub.example.invalid',ids)
        import time
        with patch('time.time',return_value=time.time()+31),self.assertRaises(ValueError):
            svc.verify_link(cipher,token)

    @patch('smtplib.SMTP')
    def test_smtp_check(self,client):
        conn=client.return_value
        conn.noop.return_value=(250,b'OK')
        config=self.mail|dict(username='test',password='temporary')
        self.assertEqual(svc.test_smtp(config),{'status':'OK'})
        conn.starttls.assert_called_once()
        conn.login.assert_called_once()
        conn.sendmail.assert_not_called()
        conn.starttls.side_effect=smtplib.SMTPNotSupportedError('Missing TLS')
        with self.assertRaises(ValueError):
            svc.test_smtp(config)
        conn.login.assert_called_once()
        with self.assertRaises(ValueError):
            svc.test_smtp(config|dict(tls='plain'))
        conn.sendmail.assert_not_called()

    @patch('backend.services.connections.Connection')
    @patch('backend.services.connections.Server')
    def test_ldap_check(self,server,connection):
        config=dict(host='ldap.example.invalid',port=389,tls='starttls',bind_dn='cn=test,dc=invalid',
                    password='temporary',base_dn='dc=invalid')
        conn=connection.return_value
        conn.entries=[object()]
        self.assertEqual(svc.test_ldap(config),{'status':'OK'})
        conn.start_tls.assert_called_once()
        conn.bind.assert_called_once()
        conn.unbind.assert_called_once()
        conn.start_tls.return_value=False
        with self.assertRaises(ValueError):
            svc.test_ldap(config)
        conn.bind.assert_called_once()
        with self.assertRaises(ValueError):
            svc.test_ldap(config|dict(tls='plain'))

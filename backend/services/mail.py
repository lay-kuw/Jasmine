import re
import smtplib
import ssl
import tempfile
from email.message import EmailMessage
from email.policy import SMTP
from email.utils import formatdate, make_msgid
from urllib.parse import urlsplit

from .storage import archive, hold, MAX_ARCHIVE_INPUT

ADDRESS = re.compile(r"[A-Za-z0-9_+.-]{1,64}@[a-zA-Z0-9.-]{1,253}")


def _validate(config,to,cc):
    recipients = list(to)+list(cc)
    allowed = {v.lower() for v in config['allowed']}
    if not to or len(recipients)>100:
        raise ValueError('Invalid recipients')
    for addr in recipients+[config['sender']]:
        if not ADDRESS.fullmatch(addr) or '..' in addr or addr.startswith('.') or '.@' in addr:
            raise ValueError('Invalid address')
    for addr in recipients:
        if addr.lower() not in allowed and addr.split('@')[1].lower() not in allowed:
            raise ValueError('Recipient denied')
    mode = config.get('tls','starttls')
    if mode not in ('implicit','starttls','plain') or (mode=='plain' and (config.get('username') or config.get('password'))):
        raise ValueError('Invalid SMTP security mode')


def _message(config,to,cc,subject,body,payload=None,difference=None):
    msg = EmailMessage(policy=SMTP)
    msg['From'] = config['sender']
    msg['To'] = ', '.join(to)
    if cc:
        msg['Cc'] = ', '.join(cc)
    msg['Subject'] = subject
    msg['Message-ID'] = make_msgid(domain=config['sender'].split('@')[1])
    msg['Date'] = formatdate(localtime=False)
    msg.set_content(body,cte='quoted-printable')
    if difference is not None:
        msg.add_attachment(difference,subtype='plain',charset='utf-8',filename='jasmine-diff.txt')
    if payload is not None:
        msg.add_attachment(payload,maintype='application',subtype='zip',filename='jasmine.zip')
    return msg.as_bytes()


def _send(config,recipients,msg):
    mode = config.get('tls','starttls')
    transport = smtplib.SMTP_SSL if mode=='implicit' else smtplib.SMTP
    options = dict(timeout=int(config.get('timeout',60)))
    if mode!='plain':
        context = ssl.create_default_context(cafile=config.get('ca_file') or None)
        if mode=='implicit':
            options['context'] = context
    port = int(config.get('port',465 if mode=='implicit' else 587))
    ambiguous = False
    conn = None
    try:
        conn = transport(config['host'],port,**options)
        if mode=='starttls':
            conn.starttls(context=context)
        if config.get('username'):
            conn.login(config['username'],config['password'])
        if msg is None:
            return 'OK' if conn.noop()[0]==250 else 'FAILED'
        ambiguous = True
        refused = conn.sendmail(config['sender'],recipients,msg)
        return 'PARTIAL' if refused else 'ACCEPTED'
    except (smtplib.SMTPResponseException,smtplib.SMTPRecipientsRefused,smtplib.SMTPNotSupportedError):
        return 'FAILED'
    except OSError:
        return 'UNKNOWN' if ambiguous else 'FAILED'
    finally:
        if conn is not None:
            try:
                conn.quit()
            except OSError:
                conn.close()


def send_mail(config,root,metas,to,*,cc=(),subject='Jasmine Hub',body='',policy='',url='',difference=None):
    """Send once, after the caller has authorized recipients, source files and SMTP settings."""
    if isinstance(to,str):
        to = [to]
    if isinstance(cc,str):
        cc = [cc] if cc else []
    _validate(config,to,cc)
    if difference is not None and policy in ('url','split'):
        return dict(status='NEEDS_ACTION',parts=[])
    if policy=='cancel':
        return dict(status='CANCELLED',parts=[])
    if policy not in ('','split','summary','url'):
        raise ValueError('Unknown mail policy')
    if any(c in subject for c in '\r\n') or len(subject)>255 or len(body)>65536:
        raise ValueError('Invalid message')
    limit = int(config.get('max_bytes',20_000_000))
    def prepare(rows,tag=''):
        if policy not in ('summary','url') and sum(m['size'] for m in rows)>MAX_ARCHIVE_INPUT:
            return None
        summary = '\n'.join(f"{m['name']} | {m['status']} | {m['size']} B" for m in rows)
        text = body+'\n\n'+summary
        if policy=='url':
            location = urlsplit(url)
            if location.scheme!='https' or not location.hostname or location.username or '\n' in url or '\r' in url:
                raise ValueError('Authenticated HTTPS link required')
            text += '\n'+url
        payload = archive(root,rows) if difference is None and rows and policy not in ('summary','url') else None
        if payload and len(payload)*4//3>limit:
            return None
        wire = _message(config,to,cc,subject+tag,text,payload,None if policy=='summary' else difference)
        return wire if len(wire)<=limit else None

    with hold(root,metas), tempfile.TemporaryFile(dir=root) as spool:
        messages = []
        def stage(wire):
            if wire is None:
                messages.append(None)
            else:
                messages.append(spool.write(wire))
        if policy!='split' or not metas:
            stage(prepare(metas))
        else:
            # Bisect by device so that a capture is never split across messages.
            batches = [metas]
            while batches:
                rows = batches.pop()
                message = prepare(rows,f' [{len(messages)+1}]')
                if message is None and len(rows)>1:
                    mid = len(rows)//2
                    batches.extend([rows[mid:],rows[:mid]])
                else:
                    stage(message)
        if any(msg is None for msg in messages):
            return dict(status='NEEDS_ACTION',parts=[])
        parts = []
        spool.seek(0)
        for i,length in enumerate(messages,1):
            msg = spool.read(length)
            if len(msg)!=length:
                raise OSError("Incomplete message")
            state = _send(config,list(to)+list(cc),msg)
            parts.append(dict(part=i,size=len(msg),status=state))
            if state=='UNKNOWN':
                break
    states = {p['status'] for p in parts}
    state = 'UNKNOWN' if 'UNKNOWN' in states else 'PARTIAL' if len(states)>1 else states.pop()
    return dict(status=state,parts=parts)

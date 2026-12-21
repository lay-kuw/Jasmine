import difflib
import html
import re
import time
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import regex
from croniter import croniter


def mask(text):
    text = re.sub(r'(?is)-----BEGIN [^-\n]*PRIVATE KEY-----.*?(?:-----END [^-\n]*PRIVATE KEY-----|\Z)','[REDACTED]',text)
    return re.sub(r'(?im)\b(password|passwd|secret|community|token|api[_-]?key|authorization|private-key|pre-shared-key|authentication-key|key-string)\b[^\r\n]*',
                  r'\1 [REDACTED]',text)


def diff(a,b,spaces=False,timestamps=False,counters=False,exclude='',*,large=False):
    max_bytes,max_lines=(16*2**20,200000) if large else (2**20,10000)
    if (len(exclude)>256 or any(len(x.encode())>max_bytes or x.count('\n')>max_lines for x in (a,b))):
        raise ValueError('Diff limit exceeded')
    try:
        pattern = regex.compile(exclude) if exclude else None
    except regex.error:
        raise ValueError('Invalid exclusion') from None
    counts = []
    deadline = time.monotonic()+(28 if large else 3)
    def normalize(text):
        lines = []
        excluded = 0
        for line in text.splitlines(keepends=True):
            if len(lines)>max_lines or time.monotonic()>deadline:
                raise ValueError('Diff complexity limit')
            try:
                if pattern and pattern.search(line,timeout=.02):
                    excluded += 1
                    continue
            except TimeoutError:
                raise ValueError('Exclusion timed out') from None
            if spaces:
                line = ' '.join(line.split())+'\n'
            if timestamps:
                line = re.sub(r'\b(?:\d{4}-\d\d-\d\d[T ])?\d\d:\d\d:\d\d(?:\.\d+)?Z?\b','[TIME]',line)
            if counters:
                line = re.sub(r'(?i)(\b(?:packets|bytes|errors|drops|counter)\s*[:=]?\s*)\d+',r'\1[N]',line)
            lines.append(line)
        counts.append(excluded)
        return lines
    left, right = normalize(a), normalize(b)
    chunks = []
    for line in difflib.unified_diff(left,right,'A','B'):
        if time.monotonic()>deadline:
            raise ValueError('Diff complexity limit')
        chunks.append(line if line.endswith('\n') else line+'\n\\ No newline at end of file\n')
    text = ''.join(chunks)
    return dict(text=text,html='<!doctype html><meta charset="utf-8"><pre>'+html.escape(text)+'</pre>',
                counts=counts,rules=dict(version=1,spaces=spaces,timestamps=timestamps,counters=counters,exclude=exclude))


def next_run(spec,now):
    try:
        zone = ZoneInfo(spec.get('timezone','Asia/Tokyo'))
        current = datetime.fromtimestamp(now,zone)
        if spec.get('cron'):
            pattern = spec['cron']
            if len(pattern)>128 or len(pattern.split())!=5 or not re.fullmatch(r'[0-9*, /-]+',pattern):
                raise ValueError
        elif 'interval' in spec:
            seconds = int(spec['interval'])
            if not 60<=seconds<=366*86400:
                raise ValueError
            return now+seconds
        else:
            h,m = map(int,spec['time'].split(':'))
            day = int(spec.get('day',1))
            weekday = int(spec.get('weekday',0))
            pattern = {'daily':f'{m} {h} * * *','weekly':f'{m} {h} * * {weekday}',
                       'monthly':f'{m} {h} {day} * *'}[spec['frequency']]
        result = croniter(pattern,current,max_years_between_matches=8).get_next(datetime)
        if result.timestamp()<=now:
            raise ValueError
        return result.timestamp()
    except (ValueError,TypeError,KeyError,OverflowError,ZoneInfoNotFoundError):
        raise ValueError('Invalid schedule') from None

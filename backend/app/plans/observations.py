"""Anonymous, fixed official sources. No workspace parameters leave the server."""
import hashlib
import json
import re
import time
from datetime import date, datetime, timezone
from decimal import Decimal
from threading import Lock
from urllib.request import Request, urlopen

from sqlalchemy import text

SOURCES = {
    'WPU0911': ('미 노동통계국 · 목재 펄프 생산자물가지수', 'https://api.bls.gov/publicAPI/v2/timeseries/data/WPU0911', '월별', '1982=100', None),
    'H10-KRW': ('미 연방준비제도 · 원/달러 환율', 'https://www.federalreserve.gov/releases/h10/hist/dat00_ko.htm', '일별', 'KRW/USD', 'KRW'),
}
_gates = {series: Lock() for series in SOURCES}
_attempt = {}


def parse(series, data):
    if series == 'WPU0911':
        packet = json.loads(data)
        entry = packet['Results']['series'][0]
        if packet['status'] != 'REQUEST_SUCCEEDED' or entry['seriesID'] != series:
            raise ValueError('Unexpected BLS response')
        rows = [(f"{r['year']}-{r['period'][1:]}-01", r['value']) for r in entry['data']
                if re.fullmatch(r'M(0[1-9]|1[0-2])', r['period'])]
        published = None
    else:
        rows = [(datetime.strptime(day, '%d-%b-%y').date().isoformat(), rate)
                for day, rate in re.findall(r'<th[^>]*>\s*(\d{1,2}-[A-Z]{3}-\d{2})\s*</th>\s*<td[^>]*>\s*([\d.]+)\s*</td>', data, re.I)]
        match = re.search(r'Release Date:\s*([A-Za-z]+, [A-Za-z]+ \d{1,2}, \d{4})', data)
        published = datetime.strptime(match[1], '%A, %B %d, %Y').date().isoformat() if match else None
    rows = sorted((d, v) for d, v in rows if re.fullmatch(r'\d+(?:\.\d+)?', v) and Decimal(v) > 0)
    if len(rows) < 2:
        raise ValueError('Insufficient observations')
    return rows[-2:], published


def fetch(series):
    title, url, frequency, unit, currency = SOURCES[series]
    with urlopen(Request(url, headers={'User-Agent': 'Chungpamo scenario reference/1'}), timeout=8) as response:
        raw = response.read(4_000_001)
    if len(raw) > 4_000_000:
        raise ValueError('Unexpected response size')
    rows, published = parse(series, raw.decode())
    prior, latest = rows
    collected = datetime.now(timezone.utc).isoformat()
    return dict(series=series, title=title, url=url, frequency=frequency, unit=unit, currency=currency,
                observed=latest[0], value=latest[1], previous_date=prior[0], previous=prior[1],
                change_pct=str(((Decimal(latest[1])/Decimal(prior[1])-1)*100).quantize(Decimal('.0001'))),
                released=published, collected=collected, source_sha256=hashlib.sha256(raw).hexdigest(),
                version=hashlib.sha256(json.dumps([series, rows, published, collected]).encode()).hexdigest())


def observations(db, refresh):
    output = []
    for series in SOURCES:
        with db.connect() as c:
            snap = c.execute(text('SELECT snapshot FROM public.external_observation WHERE series=:s ORDER BY collected_at DESC LIMIT 1'), {'s':series}).scalar()
        status = '보관 자료' if snap else '수집 전'
        now = datetime.now(timezone.utc)
        recent = snap and (now - datetime.fromisoformat(snap['collected'])).total_seconds() < 3600
        if refresh and recent:
            status = '1시간 이내 수집 자료'
        elif refresh and _gates[series].acquire(blocking=False):
            try:
                when, last_status = _attempt.get(series, (float('-inf'), ''))
                if time.monotonic() - when < 300:
                    status = last_status
                else:
                    try:
                        new = fetch(series)
                    except (OSError, ValueError, LookupError):
                        status = '외부 조회 실패'
                    else:
                        with db.begin() as c:
                            c.execute(text('INSERT INTO public.external_observation VALUES (:v,:s,:t,CAST(:j AS jsonb))'),
                                      dict(v=new['version'],s=series,t=new['collected'],j=json.dumps(new)))
                        snap, status = new, '조회 완료'
                    _attempt[series] = time.monotonic(), status
            finally:
                _gates[series].release()
        elif refresh:
            status = '다른 조회 진행 중'
        stale = snap and (date.today()-date.fromisoformat(snap['observed'])).days > (75 if series=='WPU0911' else 10)
        output.append(dict(series=series, status=status, stale=bool(stale), snapshot=snap))
    return output

#!/usr/bin/env python3
"""DATA36: market-only refresh of the DATA35 research candidate (research, not promoted).

Approved by Flavio on 2026-12-05 ("Vai" to the queue regeneration).
Fundamentals are byte-preserved. A new market base is built from the 2026-11-09 base (b5cd5a..., the one
DATA34 was rebased on) by replacing ONLY the market fields with a fresh bulk read of the same source
(Nasdaq public screener). The candidate's market fields must equal the old base before replacement.
No formula, weight, threshold or non-market field changes.
Usage: br04_data36_market_refresh.py DATA35.csv BASE_20261109.csv NASDAQ_SCREENER.json RETRIEVED_AT_UTC OUT_DIR
"""
import csv, hashlib, io, json, math, sys
from pathlib import Path

INPUT_SHA = '0e9e95c2b1138440d755fd786280a0e203edf9fe5d790fc2f27ffd8387da2e22'
BASE_SHA = 'b5cd5a7f8d36c34b48f1639be3b6373abe320c87d7e1b347bf9151046f0d5c8e'
MARKET_FIELDS = ('market_price', 'market_cap', 'market_data_as_of', 'market_data_retrieved_at_utc', 'market_data_source',
                 'market_data_source_symbol', 'market_data_as_of_status', 'market_data_status')
sha = lambda raw: hashlib.sha256(raw).hexdigest()


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def pos(v):
    if v is None:
        return None
    t = str(v).strip().replace('$', '').replace(',', '')
    try:
        x = float(t)
    except ValueError:
        return None
    return x if math.isfinite(x) and x > 0 else None


def variants(s):
    out = [s]
    if '.' in s: out.append(s.replace('.', '-'))
    if '-' in s: out.append(s.replace('-', '.'))
    return list(dict.fromkeys(out))


def main(cand_p, base_p, screener_p, retrieved_at, out_dir):
    cand_raw, base_raw = Path(cand_p).read_bytes(), Path(base_p).read_bytes()
    require(sha(cand_raw) == INPUT_SHA, 'DATA35 hash mismatch')
    require(sha(base_raw) == BASE_SHA, 'market base hash mismatch')
    rd = csv.DictReader(io.StringIO(cand_raw.decode(), newline='')); header = rd.fieldnames; rows = list(rd)
    bd = csv.DictReader(io.StringIO(base_raw.decode(), newline='')); base = {r['ticker']: r for r in bd}
    require(len(rows) == 504 and set(base) == {r['ticker'] for r in rows}, 'universe mismatch')
    payload = json.loads(Path(screener_p).read_text())
    srows = ((payload or {}).get('data') or {}).get('rows') or []
    require(len(srows) > 3000, f'screener returned too few rows: {len(srows)}')
    mkt = {}
    for r in srows:
        s = str(r.get('symbol') or '').strip().upper().replace('/', '.')
        if s:
            mkt[s] = (pos(r.get('lastsale') if r.get('lastsale') is not None else r.get('lastSalePrice')), pos(r.get('marketCap')))
    changed, missing = 0, []
    for row in rows:
        t = row['ticker']
        for k in MARKET_FIELDS:
            require(row[k] == base[t][k], f'candidate market ancestry mismatch {t} {k}')
        hit = next(((s, mkt[s]) for s in variants(t) if s in mkt and None not in mkt[s]), None)
        if hit is None:
            new = dict(market_price='', market_cap='', market_data_as_of='', market_data_retrieved_at_utc=retrieved_at,
                       market_data_source='', market_data_source_symbol='', market_data_as_of_status='', market_data_status='MISSING')
            missing.append(t)
        else:
            s, (p, c) = hit
            new = dict(market_price=repr(p), market_cap=repr(c), market_data_as_of='', market_data_retrieved_at_utc=retrieved_at,
                       market_data_source='NASDAQ_PUBLIC_SCREENER', market_data_source_symbol=s,
                       market_data_as_of_status='RETRIEVAL_TIME_ONLY', market_data_status='PRESENT')
        for k in MARKET_FIELDS:
            changed += row[k] != new[k]
            row[k] = new[k]
    out = io.StringIO(newline='')
    w = csv.DictWriter(out, fieldnames=header, lineterminator='\r\n'); w.writeheader(); w.writerows(rows)
    raw = out.getvalue().encode()
    od = Path(out_dir); od.mkdir(parents=True, exist_ok=True)
    (od / 'DATA36_RESEARCH_NOT_PROMOTED.csv').write_bytes(raw)
    rep = dict(schema='br04_data36_market_refresh_v1', status='RESEARCH_NOT_PROMOTED', base='DATA35', input_sha256=INPUT_SHA,
               old_market_base_sha256=BASE_SHA, market_source='NASDAQ_PUBLIC_SCREENER', market_retrieved_at_utc=retrieved_at,
               screener_sha256=sha(Path(screener_p).read_bytes()), screener_rows=len(srows), candidate_sha256=sha(raw),
               rows=len(rows), columns=len(header), market_field_changes=changed, market_missing=missing,
               change='market fields only; fundamentals byte-preserved')
    (od / 'data36_report.json').write_text(json.dumps(rep, indent=1))
    print('DATA36=' + json.dumps({k: rep[k] for k in ('candidate_sha256', 'market_field_changes', 'market_missing')}))


if __name__ == '__main__':
    main(*sys.argv[1:6])

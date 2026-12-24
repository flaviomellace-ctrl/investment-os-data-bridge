#!/usr/bin/env python3
"""PROVA 24/12/2026 (solo su questo ramo, non da unire): quali fonti ufficiali rispondono dai server GitHub."""
import csv, json, os, time
from pathlib import Path
import requests
ROOT = Path(__file__).resolve().parents[1]
S = requests.Session(); S.headers["User-Agent"] = "InvestmentOSDataBridge/1.0"
def go(name, method, url, **k):
    t = time.time()
    try:
        r = S.request(method, url, timeout=(5, 20), **k); print(f"[{name}] HTTP {r.status_code} {time.time()-t:.1f}s {len(r.content)} byte"); return r
    except Exception as e:
        print(f"[{name}] {type(e).__name__} {time.time()-t:.1f}s"); return None
wl = [t.strip() for t in (ROOT/"data/watchlist_tickers.txt").read_text().splitlines() if t.strip() and not t.startswith("#")]
print("== Nasdaq: regole dichiarate per i programmi")
for u in ("https://api.nasdaq.com/robots.txt", "https://www.nasdaq.com/robots.txt"):
    r = go(u, "GET", u)
    if r is not None and r.ok: print("\n".join(l for l in r.text.splitlines() if l.strip())[:700])
print("== FINRA short interest")
r = go("finra", "POST", "https://api.finra.org/data/group/otcMarket/name/consolidatedShortInterest", headers={"Accept": "application/json"},
       json={"limit": 1000, "domainFilters": [{"fieldName": "symbolCode", "values": wl}],
             "dateRangeFilters": [{"fieldName": "settlementDate", "startDate": "2026-10-10", "endDate": "2026-12-24"}]})
if r is not None:
    if r.ok:
        rows = r.json(); print("righe", len(rows)); print(rows[0] if rows else "")
        ref = {x["ticker"]: x for x in json.load(open(ROOT/"src/_probe_short_ref.json"))}
        by = {}
        for x in rows: by.setdefault(x["symbolCode"], {})[x["settlementDate"]] = x
        for t in wl:
            d = by.get(t, {}); ds = sorted(d); a = ref.get(t, {})
            mm = a.get("short_date", ""); iso = f"{mm[6:]}-{mm[:2]}-{mm[3:5]}" if "/" in mm else mm
            f = d.get(iso, {}).get("currentShortPositionQuantity")
            print(t, "ultima", ds[-1] if ds else None, "| data Nasdaq", iso, "Nasdaq", a.get("short_interest"), "FINRA", f, "dtc", a.get("days_to_cover"), d.get(iso, {}).get("daysToCoverQuantity"),
                  "UGUALE" if f is not None and a.get("short_interest") and float(f) == float(a["short_interest"]) else "DIVERSO/MANCA")
    else: print(r.text[:300])
print("== FMP profile, un titolo per chiamata")
key = os.getenv("FMP_API_KEY", "").strip(); cur = {x["ticker"]: x for x in csv.DictReader(open(ROOT/"data/current/sp500_fundamentals.csv"))}
uni = sorted(cur); test = wl + [uni[i] for i in range(5, len(uni), 33)][:15]; ok = 0
for t in test:
    try:
        r = S.get("https://financialmodelingprep.com/stable/profile", params={"symbol": t.replace(".", "-"), "apikey": key}, timeout=20)
        j = r.json() if r.ok else None; x = j[0] if isinstance(j, list) and j else {}
        mc, old = x.get("marketCap"), cur.get(t, {}).get("market_cap"); ok += bool(mc and x.get("price"))
        print(t, r.status_code, "prezzo", x.get("price"), "cap/Nasdaq 14-12:", f"{mc/float(old):.3f}" if mc and old else None)
    except Exception as e: print(t, type(e).__name__)
    time.sleep(0.3)
print("FMP presenti", ok, "su", len(test))
print("== Alpha Vantage, esempio dimostrativo pubblico")
r = go("alphavantage", "GET", "https://www.alphavantage.co/query", params={"function": "EARNINGS_ESTIMATES", "symbol": "IBM", "apikey": "demo"})
if r is not None and r.ok:
    j = r.json(); e = j.get("estimates") or []; print("chiavi", list(j)[:5], "righe", len(e)); print(json.dumps(e[:3], indent=0)[:1800] if e else json.dumps(j)[:400])

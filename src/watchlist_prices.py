#!/usr/bin/env python3
"""
Investment OS Data Bridge - chiusure giornaliere per lista d'attesa e coda.

Fonte gratuita: API pubblica Nasdaq (storico giornaliero con data).
Scrive:
- data/current/watchlist_prices.csv  (ultima chiusura per ticker, con data)
- data/current/watchlist_history.csv (ultime ~10 sedute per ticker)
Nessun dato mancante viene trasformato in zero: se un ticker fallisce
la riga riporta status=MISSING.

21/12/2026 (correzione approvata da Flavio): dal 17/12 api.nasdaq.com non risponde dai runner GitHub
(ReadTimeout). Con 3 tentativi da 30 s per ticker lo step durava ~26 minuti e il job (30 min) veniva
annullato, perdendo anche campanelli EARLY WARNING e filing SEC. Ora:
- timeout breve (connessione 5 s, lettura 15 s) e 2 tentativi;
- interruttore: dopo NET_FAIL_LIMIT errori di rete consecutivi la fonte e' considerata irraggiungibile
  e i ticker restanti sono MISSING senza ulteriori richieste;
- se TUTTI i ticker sono MISSING i file esistenti NON vengono sovrascritti (restano le ultime chiusure
  buone, con la loro data: il Sentinel ne vede l'eta') e lo script esce con codice 1.

22/12/2026: riserva Yahoo Finance. I ticker che la fonte primaria non fornisce vengono letti dalla chart API di
Yahoo (la stessa gia' usata da margine_data.py), con chiusure NON rettificate per i dividendi, confrontabili con
quelle Nasdaq. La colonna `source` dice sempre da dove viene ogni prezzo. La seduta in corso viene scartata: entra
solo una chiusura definitiva (almeno CLOSE_LAG_S secondi dopo la fine della seduta regolare).
"""

from __future__ import annotations

import csv
import datetime as dt
import os
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "data" / "current"
TICKERS_FILE = ROOT / "data" / "watchlist_tickers.txt"

NET_FAIL_LIMIT = 3          # errori di rete consecutivi prima di considerare la fonte irraggiungibile
TIMEOUT = (5, 15)            # (connessione, lettura) in secondi
NET_ERRORS = {"ReadTimeout", "ConnectTimeout", "ConnectionError", "Timeout", "SSLError", "ProxyError"}

URL = "https://api.nasdaq.com/api/quote/{sym}/historical"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.nasdaq.com/",
}


def num(text):
    if text is None:
        return None
    t = str(text).replace("$", "").replace(",", "").strip()
    try:
        return float(t)
    except ValueError:
        return None


def fetch(sym: str, days: int = 20):
    today = dt.date.today()
    params = {
        "assetclass": "stocks",
        "fromdate": (today - dt.timedelta(days=days)).isoformat(),
        "todate": today.isoformat(),
        "limit": "50",
    }
    last_err = ""
    for attempt in range(2):
        try:
            r = requests.get(URL.format(sym=sym.replace(".", "/")), headers=HEADERS,
                             params=params, timeout=TIMEOUT)
            if r.status_code == 200:
                rows = (((r.json() or {}).get("data") or {}).get("tradesTable") or {}).get("rows") or []
                out = []
                for row in rows:
                    d = dt.datetime.strptime(row["date"], "%m/%d/%Y").date().isoformat()
                    out.append({"date": d, "close": num(row.get("close")),
                                "volume": num(row.get("volume"))})
                out = [x for x in out if x["close"] is not None]
                out.sort(key=lambda x: x["date"])
                if out:
                    return out, ""
                last_err = "zero righe"
            else:
                last_err = f"HTTP {r.status_code}"
        except Exception as exc:  # rete o JSON
            last_err = type(exc).__name__
        time.sleep(2 + attempt * 3)
    return [], last_err


CLOSE_LAG_S = 900           # attesa dopo la chiusura regolare prima di considerare definitivo il prezzo
YAHOO_SOURCE = "query1.finance.yahoo.com chart (close non rettificata)"
NASDAQ_SOURCE = "api.nasdaq.com historical"


def yahoo_rows(result: dict, now_ts: float) -> list[dict]:
    """Righe {date, close, volume} da una risposta chart di Yahoo, solo sedute concluse, chiusura non rettificata."""
    meta = result.get("meta") or {}
    off = int(meta.get("gmtoffset") or 0)
    day = lambda ts: dt.datetime.fromtimestamp(ts + off, dt.timezone.utc).date().isoformat()
    reg = ((meta.get("currentTradingPeriod") or {}).get("regular")) or {}
    open_day = day(reg["start"]) if reg.get("start") and now_ts < reg.get("end", 0) + CLOSE_LAG_S else None
    q = ((result.get("indicators") or {}).get("quote") or [{}])[0]
    out = {}
    for ts, c, v in zip(result.get("timestamp") or [], q.get("close") or [], q.get("volume") or []):
        d = day(ts)
        if c is None or d == open_day:
            continue
        out[d] = {"date": d, "close": round(float(c), 4), "volume": float(v) if v is not None else None}
    return [out[k] for k in sorted(out)]


def fetch_yahoo(sym: str):
    from margine_data import chart  # stessa funzione usata per i dati de Il Margine
    res, err = chart(sym.replace(".", "-"), "1mo", "1d")
    if not res:
        return [], err
    rows = yahoo_rows(res, time.time())
    return rows, "" if rows else "nessuna seduta conclusa"


def fill_from_fallback(results, fallback_fn=None, pause=0.4):
    """Completa con la fonte di riserva i ticker senza righe. Restituisce (ticker, righe, errore, fonte)."""
    fallback_fn = fallback_fn or fetch_yahoo
    out = []
    for sym, rows, err in results:
        if rows:
            out.append((sym, rows, err, NASDAQ_SOURCE))
            continue
        frows, ferr = fallback_fn(sym)
        out.append((sym, frows, "" if frows else f"{err}; riserva: {ferr}", YAHOO_SOURCE if frows else NASDAQ_SOURCE))
        if pause:
            time.sleep(pause)
    return out


def collect(tickers, fetch_fn=None, pause=1.0):
    """Scarica i ticker in ordine; dopo NET_FAIL_LIMIT errori di rete consecutivi smette di chiamare la fonte."""
    fetch_fn = fetch_fn or fetch
    results, consecutive_net, breaker = [], 0, False
    for sym in tickers:
        if breaker:
            results.append((sym, [], "fonte irraggiungibile, non interrogata"))
            continue
        rows, err = fetch_fn(sym)
        results.append((sym, rows, err))
        if rows:
            consecutive_net = 0
        elif err in NET_ERRORS:
            consecutive_net += 1
            if consecutive_net >= NET_FAIL_LIMIT:
                breaker = True
        else:
            consecutive_net = 0
        if pause:
            time.sleep(pause)
    return results


def main() -> int:
    tickers = [t.strip().upper() for t in TICKERS_FILE.read_text().splitlines()
               if t.strip() and not t.startswith("#")]
    fetched_at = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    latest, history, missing = [], [], 0
    for sym, rows, err, source in fill_from_fallback(collect(tickers)):
        if rows:
            last = rows[-1]
            prev = rows[-2]["close"] if len(rows) > 1 else None
            chg = round((last["close"] / prev - 1) * 100, 2) if prev else ""
            latest.append({"ticker": sym, "date": last["date"], "close": last["close"],
                           "prev_close": prev if prev is not None else "",
                           "change_pct": chg, "status": "PRESENT",
                           "source": source, "fetched_at_utc": fetched_at})
            for x in rows[-10:]:
                history.append({"ticker": sym, "date": x["date"], "close": x["close"]})
        else:
            missing += 1
            latest.append({"ticker": sym, "date": "", "close": "", "prev_close": "",
                           "change_pct": "", "status": f"MISSING ({err})",
                           "source": source, "fetched_at_utc": fetched_at})
        print(f"{sym}: {latest[-1]['status']} {latest[-1]['date']} {latest[-1]['close']} [{source}]")

    if missing == len(tickers):
        print(f"ticker: {len(tickers)}, missing: {missing}. Fonte irraggiungibile: file esistenti NON sovrascritti.")
        return 1
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with open(OUT_DIR / "watchlist_prices.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(latest[0].keys()))
        w.writeheader()
        w.writerows(latest)
    with open(OUT_DIR / "watchlist_history.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["ticker", "date", "close"])
        w.writeheader()
        w.writerows(history)
    print(f"ticker: {len(tickers)}, missing: {missing}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

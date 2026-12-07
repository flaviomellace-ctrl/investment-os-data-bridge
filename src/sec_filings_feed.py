#!/usr/bin/env python3
"""
Feed dei filing SEC recenti per i titoli sorvegliati (approvato da Flavio il 07/12/2026).

Per ogni titolo di data/watchlist_tickers.txt legge SEC submissions e scrive tutti i filing degli ultimi
LOOKBACK_DAYS giorni, esclusi i moduli insider di routine (3, 4, 5, 144: già riassunti in early_warning.csv).
Serve al Daily Sentinel per confrontare in modo deterministico "cosa è stato depositato dalla precedente
esecuzione", invece di affidarsi alla ricerca web.

Uscite:
- data/current/sec_filings_recent.csv
- data/current/sec_filings_status.json

Classe (stesse voci di EARLY WARNING v1.1, nessuna soglia nuova):
- ROSSO: 8-K con voce 4.02, 1.03 o 4.01
- ATTENZIONE: 8-K con voce 2.05, 2.06 o 5.02
- RISULTATI: 8-K con voce 2.02, oppure 10-Q / 10-K
- ALTRO: tutto il resto
La classe è un'etichetta di lettura: il Sentinel apre comunque il documento prima di scrivere un evento.
Dati mancanti: status MISSING, mai riga vuota spacciata per "nessun filing".
"""
from __future__ import annotations

import csv
import datetime as dt
import json
import os
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "current"
TICKERS = ROOT / "data" / "watchlist_tickers.txt"
LOOKBACK_DAYS = 14
SKIP_FORMS = {"3", "4", "5", "144", "3/A", "4/A", "5/A", "144/A"}
EMAIL = os.getenv("SEC_CONTACT_EMAIL", "").strip()
SEC = requests.Session()
SEC.headers.update({"User-Agent": f"InvestmentOSDataBridge/1.0 {EMAIL}" if EMAIL else
                    "InvestmentOSDataBridge/1.0 contact-missing", "Accept-Encoding": "gzip, deflate"})
FIELDS = ["ticker", "cik", "form", "filing_date", "acceptance_datetime", "items", "classe",
          "description", "accession", "url"]


def get(url):
    for a in range(3):
        try:
            r = SEC.get(url, timeout=30)
            if r.status_code == 200:
                return r
            if r.status_code in (403, 404):
                return None
        except Exception:
            pass
        time.sleep(1.5 + 2 * a)
    return None


def classify(form: str, items: str) -> str:
    its = {i.strip() for i in (items or "").split(",") if i.strip()}
    if form.startswith("8-K"):
        if its & {"4.02", "1.03", "4.01"}:
            return "ROSSO"
        if its & {"2.05", "2.06", "5.02"}:
            return "ATTENZIONE"
        if "2.02" in its:
            return "RISULTATI"
        return "ALTRO"
    if form.split("/")[0] in ("10-Q", "10-K"):
        return "RISULTATI"
    return "ALTRO"


def rows_from_submissions(ticker: str, cik: int, sub: dict, today: dt.date) -> list[dict]:
    rec = (sub.get("filings") or {}).get("recent") or {}
    keys = ["form", "filingDate", "acceptanceDateTime", "items", "accessionNumber",
            "primaryDocument", "primaryDocDescription"]
    cols = [rec.get(k, []) for k in keys]
    n = len(cols[0])
    out = []
    for i in range(n):
        form, fdate, acc_dt, items, acc, doc, desc = (c[i] if i < len(c) else "" for c in cols)
        if form in SKIP_FORMS or not fdate:
            continue
        if (today - dt.date.fromisoformat(fdate)).days > LOOKBACK_DAYS:
            continue
        url = (f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc.replace('-', '')}/{doc}"
               if acc and doc else "")
        out.append({"ticker": ticker, "cik": cik, "form": form, "filing_date": fdate,
                    "acceptance_datetime": acc_dt, "items": items or "", "classe": classify(form, items),
                    "description": desc or "", "accession": acc, "url": url})
    out.sort(key=lambda r: (r["acceptance_datetime"], r["accession"]), reverse=True)
    return out


def main() -> int:
    today = dt.date.today()
    tickers = [t.strip().upper() for t in TICKERS.read_text().splitlines() if t.strip() and not t.startswith("#")]
    r = get("https://www.sec.gov/files/company_tickers.json")
    cmap = {v["ticker"].upper(): int(v["cik_str"]) for v in r.json().values()} if r else {}
    rows, missing = [], []
    for t in tickers:
        cik = cmap.get(t)
        sub = None
        if cik:
            sr = get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json")
            time.sleep(0.15)
            sub = sr.json() if sr else None
        if not sub:
            missing.append(t)
            print(t, "MISSING")
            continue
        got = rows_from_submissions(t, cik, sub, today)
        rows += got
        print(t, len(got), "filing")
    OUT.mkdir(parents=True, exist_ok=True)
    with open(OUT / "sec_filings_recent.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
    (OUT / "sec_filings_status.json").write_text(json.dumps({
        "version": "SEC_FILINGS_FEED v1.0",
        "fetched_at_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "lookback_days": LOOKBACK_DAYS,
        "acceptance_datetime_note": "valore EDGAR grezzo (acceptanceDateTime): usare per l'ordine, la data vale filing_date",
        "n_tickers": len(tickers), "n_filings": len(rows), "missing": missing}, indent=1))
    return 1 if len(missing) == len(tickers) else 0


if __name__ == "__main__":
    sys.exit(main())

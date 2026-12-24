#!/usr/bin/env python3
"""Controllo di salute dei dati automatici. Esce con codice 1 e scrive health_report.md se qualcosa è vecchio o mancante."""
import csv
import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from market_calendar import covered, last_closed_session, sessions_between  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
CUR = ROOT / "data" / "current"
NOW = dt.datetime.now(dt.timezone.utc)
problems, ok = [], []


def age_days(ts):
    t = dt.datetime.fromisoformat(ts.replace("Z", "+00:00"))
    return (NOW - t).total_seconds() / 86400


class MissingSource(Exception):
    """Dato dichiarato MISSING dallo script che lo produce: il messaggio va nel rapporto cosi' com'e'."""


def check(name, fn, max_days):
    try:
        ts, detail = fn()
        a = age_days(ts)
        (problems if a > max_days else ok).append(f"{name}: aggiornato {ts} ({a:.1f} giorni fa) {detail}".strip())
    except MissingSource as exc:
        problems.append(f"{name}: {exc}")
    except Exception as exc:
        problems.append(f"{name}: illeggibile o assente ({type(exc).__name__})")


def prices():
    rows = list(csv.DictReader(open(CUR / "watchlist_prices.csv")))
    miss = [r["ticker"] for r in rows if r["status"] != "PRESENT"]
    return rows[0]["fetched_at_utc"], f"mancanti: {','.join(miss)}" if miss else ""


def margine():
    d = json.load(open(CUR / "margine_status.json"))
    return d["fetched_at_utc"], f"{d['present']}/{d['total']} simboli"


def warning():
    d = json.load(open(CUR / "early_warning_status.json"))
    return d["fetched_at_utc"], f"{d['n']} titoli, {d['flagged']} con campanelli"


def estimates():
    files = sorted((ROOT / "data" / "estimates").glob("*.csv"))
    rows = list(csv.DictReader(open(files[-1])))
    present = sum(1 for r in rows if r["status"] == "PRESENT")
    return files[-1].stem + "T23:00:00Z", f"{present}/{len(rows)} con stime"


def fundamentals():
    m = json.load(open(CUR / "manifest.json"))
    ts = m.get("generated_at_utc") or m.get("generated_at") or m.get("updated_at_utc")
    return ts, ""


def market_weekly():
    """24/12/2026: MISSING e' sempre un problema, anche se l'esecuzione che lo ha registrato e' recente."""
    b = json.load(open(CUR / "manifest.json"))["br05_market_enrichment"]
    if b.get("market_data_status") == "MISSING":
        raise MissingSource(f"MISSING, Nasdaq non risponde; ultimo dato buono {b.get('last_present_at_utc') or 'nella storia git'}")
    return b["updated_at_utc"], f"copertura {b['coverage_price_and_market_cap_pct']}%"


def price_session():
    """07/12/2026: i prezzi devono essere dell'ultima seduta NYSE chiusa, non solo 'recenti'."""
    rows = list(csv.DictReader(open(CUR / "watchlist_prices.csv")))
    exp = last_closed_session(NOW)
    dates = [r["date"] for r in rows if r["status"] == "PRESENT" and r["date"]]
    if not covered(NOW.date()):
        problems.append(f"Calendario NYSE: anno {NOW.year} non coperto in src/market_calendar.py, da aggiornare")
    if not dates:
        problems.append("Prezzi lista d'attesa: nessuna chiusura PRESENT")
        return
    latest = dt.date.fromisoformat(max(dates))
    old = sorted({r["ticker"] for r in rows if r["status"] == "PRESENT" and r["date"] < exp.isoformat()})
    lag = sessions_between(latest, exp)
    msg = f"Seduta dei prezzi: ultima {latest}, attesa {exp}"
    if lag > 0:
        problems.append(f"{msg} ({lag} sedute indietro)")
    elif old:
        problems.append(f"{msg}; titoli fermi a una seduta precedente: {','.join(old)}")
    else:
        ok.append(msg)


def filings():
    d = json.load(open(CUR / "sec_filings_status.json"))
    miss = d.get("missing") or []
    return d["fetched_at_utc"], f"{d['n_filings']} filing su {d['n_tickers']} titoli" + (
        f", mancanti: {','.join(miss)}" if miss else "")


weekend = NOW.weekday() >= 5
slack = 2 if not weekend else 3
check("Prezzi lista d'attesa", prices, slack + 0.5)
check("Dati Il Margine", margine, slack + 0.5)
check("Campanelli EARLY WARNING", warning, slack + 0.5)
check("Archivio stime", estimates, slack + 1)
check("Filing SEC recenti", filings, slack + 0.5)
price_session()
check("Fondamentali S&P 500 (settimanale)", fundamentals, 8)
check("Prezzo e capitalizzazione S&P 500 (settimanale)", market_weekly, 8)

report = ["# Salute dei dati automatici", f"Controllo: {NOW.strftime('%Y-%m-%d %H:%M UTC')}", ""]
report += ["## Problemi"] + [f"- {p}" for p in problems] if problems else ["Nessun problema."]
report += ["", "## In regola"] + [f"- {o}" for o in ok]
(ROOT / "health_report.md").write_text("\n".join(report) + "\n")
print("\n".join(report))
sys.exit(1 if problems else 0)

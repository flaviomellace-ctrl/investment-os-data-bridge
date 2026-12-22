#!/usr/bin/env python3
"""
Verifica in avanti della lista congelata il 12/11/2026 contro l'universo da cui e' stata scelta.

Misura soltanto: non cambia punteggi, coda, soglie o regole. Serve alla Costituzione par. 24 D e 25, all'Emendamento 01
regola 7 (rivalutazione di R12 a 24 mesi) e al Weekly Report, che finora riportava "universo: MISSING".

REGOLE FISSATE PRIMA DEL PRIMO CALCOLO (22/12/2026):
- Punto di partenza: chiusura del 12/11/2026, la prima dopo il congelamento (20:55 UTC, borsa aperta fino alle 21:00).
  Stessa data per lista, universo e indici. Il prezzo del file di congelamento (screener del 09/11) non si usa.
- Universo: i titoli di data/forward_validation/UNIVERSE_FREEZE_20261109.csv (commit 757e2d3), mai aggiornato, cosi'
  chi esce dall'indice o viene ritirato resta nel conto (nessun survivorship bias).
- Rendimento totale in USD (chiusura rettificata per dividendi e frazionamenti), pesi uguali, senza ribilanciamento.
- Confronto: media della lista contro media e mediana dell'universo; posizione della media della lista tra 10.000
  panieri casuali di pari numerosita' (seme fisso); titoli oltre -50% dal punto di partenza.
- Un titolo senza prezzi recenti resta con l'ultimo prezzo disponibile e stato FERMO. Se la fonte lo cancella (ritiro dal
  listino) si riporta l'ultima misura salvata in latest.csv, sempre come FERMO: chi sparisce non esce dal conto.
  Chi non ha mai avuto un prezzo dal punto di partenza e' MISSING ed e' elencato.
- Nessun giudizio prima di 12 mesi; confronto formale a 24 mesi (12/11/2028).

Fonte: Yahoo Finance chart API (stessa funzione di margine_data.py), fonte singola.
Uscite in data/forward_validation/: latest.json, latest.csv e una copia datata AAAA-MM-DD.csv per ogni esecuzione.
"""
from __future__ import annotations

import csv
import datetime as dt
import json
import random
import statistics as st
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIR = ROOT / "data" / "forward_validation"
UNIVERSE = DIR / "UNIVERSE_FREEZE_20261109.csv"
QUEUE = DIR / "QUEUE_FREEZE_20261112.csv"
BASE = dt.date(2026, 11, 12)
PAPER_START = dt.date(2026, 11, 20)     # ultima seduta prima dell'avvio del portafoglio simulato (22/11/2026)
BENCH = {"SPY": "S&P 500 (SPY, USD, dividendi inclusi)", "IMIE.MI": "MSCI ACWI IMI (IMIE, EUR)", "EURUSD=X": "cambio"}
CRASH = -50.0
DRAWS, SEED = 10_000, 20261112
STALE_DAYS = 10


def pick_range(today: dt.date) -> str:
    d = (today - BASE).days
    return "6mo" if d < 150 else "1y" if d < 330 else "2y" if d < 690 else "5y"


def closed_series(res: dict, now_ts: float) -> dict[str, float]:
    """{data: chiusura rettificata} delle sole sedute concluse."""
    meta = res.get("meta") or {}
    off = int(meta.get("gmtoffset") or 0)
    day = lambda ts: dt.datetime.fromtimestamp(ts + off, dt.timezone.utc).date().isoformat()
    reg = ((meta.get("currentTradingPeriod") or {}).get("regular")) or {}
    open_day = day(reg["start"]) if reg.get("start") and now_ts < reg.get("end", 0) + 900 else None
    ind = res.get("indicators") or {}
    adj = (ind.get("adjclose") or [{}])[0].get("adjclose") or (ind.get("quote") or [{}])[0].get("close") or []
    return {day(t): float(v) for t, v in zip(res.get("timestamp") or [], adj) if v is not None and day(t) != open_day}


def at_or_before(s: dict[str, float], d: dt.date, max_gap: int = 5):
    ks = [k for k in s if k <= d.isoformat()]
    if not ks:
        return None
    k = max(ks)
    return (k, s[k]) if (d - dt.date.fromisoformat(k)).days <= max_gap else None


def measure(s: dict[str, float], base: dt.date, today: dt.date) -> dict:
    b = at_or_before(s, base)
    if not b:
        return {"status": "MISSING"}
    last = max(s)
    after = [v for k, v in s.items() if k >= b[0]]
    stale = (today - dt.date.fromisoformat(last)).days > STALE_DAYS
    return {"status": "FERMO" if stale else "PRESENT", "base_date": b[0], "base": b[1], "last_date": last,
            "last": s[last], "ret_pct": (s[last] / b[1] - 1) * 100, "worst_pct": (min(after) / b[1] - 1) * 100}


def carry_forward(rows: dict[str, dict], previous: list[dict]) -> dict[str, dict]:
    """Titoli oggi senza dati ma misurati in passato: ultima misura nota, stato FERMO."""
    out = dict(rows)
    for r in previous:
        t = r["ticker"]
        if t in out and out[t]["status"] == "MISSING" and r["status"] in ("PRESENT", "FERMO"):
            out[t] = {"status": "FERMO", "base_date": r["base_date"], "last_date": r["last_date"],
                      **{k: float(r[k]) for k in ("base", "last", "ret_pct", "worst_pct")}}
    return out


def random_rank(universe: list[float], queue_mean: float, n: int, draws: int = DRAWS, seed: int = SEED) -> float:
    """Quota % di panieri casuali con media inferiore a quella della lista."""
    rng = random.Random(seed)
    return sum(st.fmean(rng.sample(universe, n)) < queue_mean for _ in range(draws)) / draws * 100


def summarize(rows: dict[str, dict], queue: list[str], fx: tuple[float, float] | None) -> dict:
    ok = {t: r for t, r in rows.items() if r["status"] != "MISSING"}
    uni = [r["ret_pct"] for r in ok.values()]
    q = [ok[t]["ret_pct"] for t in queue if t in ok]
    med = st.median(uni)
    eur = lambda x: ((1 + x / 100) * fx[0] / fx[1] - 1) * 100 if fx else None
    r1 = lambda x: None if x is None else round(x, 1)
    return {
        "n_universe": len(rows), "n_measured": len(ok), "missing": sorted(t for t in rows if t not in ok),
        "stopped": sorted(t for t, r in ok.items() if r["status"] == "FERMO"),
        "n_queue": len(q), "queue_mean_pct": r1(st.fmean(q)), "queue_median_pct": r1(st.median(q)),
        "universe_mean_pct": r1(st.fmean(uni)), "universe_median_pct": r1(med),
        "excess_vs_universe_mean_pts": r1(st.fmean(q) - st.fmean(uni)),
        "queue_above_universe_median": sum(x > med for x in q),
        "random_portfolios_beaten_pct": r1(random_rank(uni, st.fmean(q), len(q))),
        "queue_mean_eur_pct": r1(eur(st.fmean(q))), "universe_mean_eur_pct": r1(eur(st.fmean(uni))),
        "queue_crashes": [t for t in queue if t in ok and ok[t]["worst_pct"] <= CRASH],
        "universe_crashes": sum(r["worst_pct"] <= CRASH for r in ok.values()),
    }


def main() -> int:
    from margine_data import chart
    now = dt.datetime.now(dt.timezone.utc)
    today, now_ts, rng = now.date(), time.time(), pick_range(now.date())
    uni = [r["ticker"] for r in csv.DictReader(open(UNIVERSE))]
    queue = [r["ticker"] for r in csv.DictReader(open(QUEUE))]
    assert not set(queue) - set(uni), "la lista deve far parte dell'universo congelato"

    def one(t):
        res, err = chart(t.replace(".", "-") if t not in BENCH else t, rng, "1d")
        time.sleep(0.3)
        return t, closed_series(res, now_ts) if res else {}, err

    with ThreadPoolExecutor(max_workers=4) as ex:
        got = {t: (s, e) for t, s, e in ex.map(one, uni + list(BENCH))}
    rows = {t: measure(got[t][0], BASE, today) for t in uni}
    present = sum(r["status"] != "MISSING" for r in rows.values())   # copertura della sola fonte, prima del riporto
    if (DIR / "latest.csv").exists():
        rows = carry_forward(rows, list(csv.DictReader(open(DIR / "latest.csv"))))
    if present < 0.9 * len(uni):
        print(f"Copertura insufficiente: {present}/{len(uni)}. Nessun file scritto.")
        return 1
    bench = {b: measure(got[b][0], BASE, today) for b in BENCH}
    fxm = bench["EURUSD=X"]
    fx = (fxm["base"], fxm["last"]) if fxm["status"] != "MISSING" else None
    out = {"measured_at_utc": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "base_close": BASE.isoformat(),
           "last_close": max(r["last_date"] for r in rows.values() if r["status"] != "MISSING"),
           "months": round((today - BASE).days / 30.44, 1), "judgement": "NESSUN GIUDIZIO prima di 12 mesi",
           **summarize(rows, queue, fx),
           "queue": {t: {k: (round(v, 2) if isinstance(v, float) else v) for k, v in rows[t].items()} for t in queue},
           "benchmarks": {b: {"name": BENCH[b], **{k: (round(v, 4) if isinstance(v, float) else v)
                                                 for k, v in m.items()}} for b, m in bench.items()}}
    im = measure(got["IMIE.MI"][0], PAPER_START, today)
    out["paper_cash_alternative"] = {"note": "IMIE dall'avvio del portafoglio simulato: costo dell'attesa in cassa",
                                     **{k: (round(v, 4) if isinstance(v, float) else v) for k, v in im.items()}}
    fields = ["ticker", "in_queue", "status", "base_date", "base", "last_date", "last", "ret_pct", "worst_pct"]
    for name in ("latest.csv", f"{out['last_close']}.csv"):
        with open(DIR / name, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
            w.writeheader()
            for t in uni:
                w.writerow({"ticker": t, "in_queue": int(t in queue),
                            **{k: (round(v, 4) if isinstance(v, float) else v) for k, v in rows[t].items()}})
    (DIR / "latest.json").write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
    print(json.dumps({k: v for k, v in out.items() if k != "queue"}, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())

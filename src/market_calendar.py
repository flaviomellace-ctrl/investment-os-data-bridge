#!/usr/bin/env python3
"""Calendario delle sedute NYSE per i controlli di freschezza (Sentinel e controllo di salute).

Festivi NYSE pubblicati per il 2026 e il 2027 (fonte: nyse.com, orari e festivi). Le chiusure anticipate
(es. 24/12, giorno dopo il Ringraziamento) sono trattate come sedute normali: il dato di chiusura esiste.
Oltre il 2027 l'elenco va aggiornato: `covered()` restituisce False e il controllo di salute lo segnala.
"""
from __future__ import annotations

import datetime as dt

NYSE_HOLIDAYS = {
    # 2026
    "2026-01-01", "2026-01-19", "2026-02-16", "2026-04-03", "2026-05-25", "2026-06-19",
    "2026-07-03", "2026-09-07", "2026-11-26", "2026-12-25",
    # 2027
    "2027-01-01", "2027-01-18", "2027-02-15", "2027-03-26", "2027-05-31", "2027-06-18",
    "2027-07-05", "2027-09-06", "2027-11-25", "2027-12-24",
}
COVERED_YEARS = {2026, 2027}
# La chiusura della seduta D compare nello storico pubblico Nasdaq tra le 23:10 e le 02:50 UTC circa
# (osservato nei commit del 01-07/12/2026). Si considera pronta da D+1 alle 03:00 UTC = D + 27 ore.
# Prima di allora la chiusura del giorno si legge solo da FMP (fonte singola).
DATA_READY_HOURS_AFTER_MIDNIGHT = 27


def is_session(d: dt.date) -> bool:
    return d.weekday() < 5 and d.isoformat() not in NYSE_HOLIDAYS


def covered(d: dt.date) -> bool:
    return d.year in COVERED_YEARS


def last_closed_session(now: dt.datetime) -> dt.date:
    """Ultima seduta NYSE il cui dato di chiusura dovrebbe essere disponibile a `now` (UTC)."""
    now = now.astimezone(dt.timezone.utc)
    d = (now - dt.timedelta(hours=DATA_READY_HOURS_AFTER_MIDNIGHT)).date()
    while not is_session(d):
        d -= dt.timedelta(days=1)
    return d


def sessions_between(a: dt.date, b: dt.date) -> int:
    """Numero di sedute in (a, b]."""
    n, d = 0, a
    while d < b:
        d += dt.timedelta(days=1)
        n += is_session(d)
    return n

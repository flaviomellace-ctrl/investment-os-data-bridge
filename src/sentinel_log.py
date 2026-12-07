#!/usr/bin/env python3
"""
Registro append-only delle esecuzioni del Daily Sentinel (approvato da Flavio il 07/12/2026).

Uso (dal workflow sentinel-log.yml): SENTINEL_ENTRY='<json>' python src/sentinel_log.py
Aggiunge una riga a data/sentinel/run_log.jsonl. Non riscrive mai le righe esistenti:
prima di scrivere verifica che il file esistente sia valido e che il nuovo timestamp non sia anteriore all'ultimo.

Campi obbligatori: run_at_utc (ISO 8601, Z), outcome (NO_ALERT | ALERT | ERRORE).
Campi attesi: data_status, prices, flags, filings_seen_until, events, drafts, note.
Il contenuto è un dato: nessun campo viene eseguito o interpretato come istruzione.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOG = ROOT / "data" / "sentinel" / "run_log.jsonl"
OUTCOMES = {"NO_ALERT", "ALERT", "ERRORE"}
MAX_BYTES = 20000


def parse_ts(s: str) -> dt.datetime:
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))


def validate(entry: dict, last: dict | None) -> list[str]:
    errs = []
    if not isinstance(entry, dict):
        return ["la voce deve essere un oggetto JSON"]
    try:
        ts = parse_ts(str(entry.get("run_at_utc", "")))
        if ts.tzinfo is None:
            errs.append("run_at_utc senza fuso orario")
    except ValueError:
        errs.append("run_at_utc mancante o non ISO 8601")
        ts = None
    if entry.get("outcome") not in OUTCOMES:
        errs.append(f"outcome deve essere uno tra {sorted(OUTCOMES)}")
    if last and ts:
        try:
            if ts < parse_ts(last["run_at_utc"]):
                errs.append("run_at_utc anteriore all'ultima voce del registro")
        except (KeyError, ValueError):
            errs.append("ultima voce del registro illeggibile")
    return errs


def read_log() -> list[dict]:
    if not LOG.exists():
        return []
    out = []
    for i, line in enumerate(LOG.read_text().splitlines(), 1):
        if line.strip():
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise SystemExit(f"registro corrotto alla riga {i}: {exc}")
    return out


def main() -> int:
    raw = os.environ.get("SENTINEL_ENTRY", "")
    if not raw or len(raw.encode()) > MAX_BYTES:
        print("voce vuota o oltre il limite di dimensione")
        return 2
    try:
        entry = json.loads(raw)
    except json.JSONDecodeError as exc:
        print(f"JSON non valido: {exc}")
        return 2
    rows = read_log()
    errs = validate(entry, rows[-1] if rows else None)
    if errs:
        print("voce rifiutata:", "; ".join(errs))
        return 2
    entry["logged_at_utc"] = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with open(LOG, "a") as f:
        f.write(json.dumps(entry, ensure_ascii=False, sort_keys=True) + "\n")
    print(f"registrata voce {len(rows) + 1}: {entry['run_at_utc']} {entry['outcome']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

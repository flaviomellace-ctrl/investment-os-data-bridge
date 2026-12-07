#!/usr/bin/env python3
"""IOS SHADOW v0.1 - variante ombra di ricerca dell'IOS V4.2 (NON produzione, NON promossa).

Scopo: shadow test di calibrazione. Il motore congelato (src/investment_os/v4_2/v4_scoring.py,
pin cbdb4e24...) e la pipeline V4.2-INTEGRATED-1.1 NON vengono modificati: questo modulo li
carica con verifica hash e sostituisce, solo in memoria e solo per la corsa ombra, la funzione
engine.ios() con shadow_ios(). BQS, gate IOS, varianti settoriali, DCF, pesi (30/25/20/15/10),
ancore lo/hi e regole di coda restano quelli congelati.

Due sole modifiche, entrambe disattivabili:

S1 SATURAZIONE. Nel motore la funzione di punteggio di ogni componente e'
       sc(x, lo, hi, p) = clip((x-lo)/(hi-lo), 0, 1) * p          (v4_scoring.py:361)
   Sopra 'hi' il componente e' piatto: a fondamentali costanti il prezzo non sposta l'IOS.
   L'ombra sostituisce il clip con una rampa C1 strettamente crescente che coincide con quella
   originale nella fascia centrale t in [A, 1-A] (A = 0,25) e ha code razionali asintotiche:
       t >  1-A : f = 1 - A^2 / (t - 1 + 2A)
       t <  A   : f = A^2 / (2A - t)
   f e' continua con derivata 1 ai raccordi, ha valori in (0,1) e non raggiunge mai 0 o 1:
   l'IOS resta in (0,100) e risponde in modo monotono al prezzo su tutto il dominio.

S2 LEASING. Il premio di leva del tasso (+1% se net_debt_to_ocf > 3, v4_scoring.py:234) usa
   un debito che esclude le passivita' per leasing operativi. L'ombra usa
       leva_ombra = (debito - cassa + leasing operativi) / OCF
   seguendo la stessa logica a limiti del costruttore BR-04 (build_br04_candidate.py:1650-1704):
   - leasing MISSING => la leva con leasing e' MISSING (mai zero), salvo che il valore congelato
     sia gia' sopra soglia: un limite inferiore resta un limite inferiore;
   - valore congelato numerico => + leasing/OCF (esatto o limite inferiore come l'originale);
   - valore congelato indeterminato => lb + leasing/OCF; se > 3 la soglia e' determinata,
     se ub <= 3 resta sotto soglia (ub include gia' le passivita' totali, leasing compresi),
     altrimenti resta indeterminato (MISSING);
   - BANK / NOT_APPLICABLE e OCF <= 0 o MISSING: invariato.
   Il trattamento congelato di una leva MISSING nel tasso (nessun premio) NON viene cambiato.
   Nota: l'OCF e' gia' al netto dei canoni, quindi il rapporto e' prudenziale (sovrastima).

Nessun accesso di rete, nessun orologio, nessun caso speciale per ticker.
"""
from __future__ import annotations

import argparse
import copy
import csv
import gzip
import hashlib
import importlib.util
import io
import json
import math
import sys
import types
from pathlib import Path
from typing import Any, Dict, List, Optional

SHADOW_VERSION = "IOS-SHADOW-0.1"
ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
PIPELINE_PATH = SRC / "v42_integrated_pipeline.py"
TAIL_A = 0.25
LEVERAGE_THRESHOLD = 3.0  # stessa soglia del motore (v4_scoring.py:234) e di BR-04
LEASE_TAG_HINT = "OperatingLease"


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def load_pipeline():
    spec = importlib.util.spec_from_file_location("v42_integrated_pipeline_shadowhost", PIPELINE_PATH)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


# ------------------------------------------------------------------ S1: rampa senza saturazione
def soft_unit(t: float, a: float = TAIL_A) -> float:
    if t > 1.0 - a:
        return 1.0 - a * a / (t - 1.0 + 2.0 * a)
    if t < a:
        return a * a / (2.0 * a - t)
    return t


def clip_unit(t: float) -> float:
    return max(0.0, min(1.0, t))


# ------------------------------------------------------------------ S2: leva con leasing
def _num(v: Any) -> Optional[float]:
    if v is None:
        return None
    s = str(v).strip()
    if s in ("", "nan", "None", "MISSING", "NA", "NOT_APPLICABLE", "CONFLICTING"):
        return None
    try:
        x = float(s)
    except ValueError:
        return None
    return x if math.isfinite(x) else None


def lease_adjusted_leverage(row: dict, frozen_value: Any, engine) -> Dict[str, Any]:
    """Return {'value': float|None|NA, 'status': str} for the discount-rate leverage input."""
    raw = (row.get("net_debt_to_ocf") or "").strip()
    if frozen_value == engine.NA or raw == "NOT_APPLICABLE":
        return dict(value=frozen_value, status="NOT_APPLICABLE_UNCHANGED")
    ocf = _num(row.get("annual_operating_cash_flow"))
    lease = _num(row.get("operating_lease_liabilities"))
    lb, ub = _num(row.get("net_debt_to_ocf_lb")), _num(row.get("net_debt_to_ocf_ub"))
    debt_tags = (row.get("total_debt_components") or "") + (row.get("long_term_debt_components") or "") \
        + (row.get("current_debt_components") or "")
    if ocf is None or ocf <= 0:
        return dict(value=frozen_value, status="OCF_NOT_POSITIVE_UNCHANGED")
    if LEASE_TAG_HINT in debt_tags:
        return dict(value=frozen_value, status="LEASE_ALREADY_IN_DEBT_UNCHANGED")
    frozen = frozen_value if isinstance(frozen_value, (int, float)) else None
    if lease is None:
        if frozen is not None and frozen > LEVERAGE_THRESHOLD:
            return dict(value=frozen, status="LEASE_MISSING_FROZEN_ABOVE_THRESHOLD_KEPT")
        return dict(value=None, status="LEASE_MISSING_LEVERAGE_MISSING")
    add = lease / ocf
    if frozen is not None:
        return dict(value=frozen + add, status="FROZEN_PLUS_LEASE")
    if lb is not None and lb + add > LEVERAGE_THRESHOLD:
        return dict(value=lb + add, status="LOWER_BOUND_PLUS_LEASE_ABOVE_THRESHOLD")
    if ub is not None and ub <= LEVERAGE_THRESHOLD:
        return dict(value=None, status="BELOW_THRESHOLD_BY_UPPER_BOUND")
    return dict(value=None, status="INDETERMINATE_MISSING")


# ------------------------------------------------------------------ IOS (copia fedele + S1/S2)
def shadow_ios(engine, c: dict, bqs_score, bqs_cov, *, soft: bool = True, lease: bool = True):
    """Same body as engine.ios() (v4_scoring.py:270-367); only sc() and the leverage input differ.

    With soft=False and lease=False it must reproduce engine.ios() exactly (tested on all rows).
    """
    E = engine
    if bqs_score is None or bqs_score < E.IOS_GATE["min_bqs"]: return None, {"gate": "BQS<60"}
    if (c.get("data_coverage_pct") or 0) < E.IOS_GATE["min_data_coverage"]: return None, {"gate": "coverage<70"}
    mod = c.get("module", "GENERAL"); variant = E.ios_variant(mod)
    mc = c.get("market_cap")
    if mc in (None, 0, E.NA, E.CONFLICTING): return None, {"gate": "market cap MISSING/CONFLICTING", "variant": variant}
    lev_in = c.get("net_debt_to_ocf")
    lev_status = "FROZEN"
    if lease and "_shadow_leverage" in c:
        lev_in, lev_status = c["_shadow_leverage"]["value"], c["_shadow_leverage"]["status"]
    r = E.discount_rate(mod, lev_in, bqs_score)

    if variant in ("IOS_BANK", "IOS_INSURANCE"):
        base, earnings, g = E._equity_value(c, r)
        if base is None:
            return None, {"gate": "book value / ROE / crescita sostenibile MISSING", "variant": variant}
        if variant == "IOS_INSURANCE":
            cr = c.get("combined_ratio")
            if cr in (None, E.NA, E.CONFLICTING):
                return None, {"gate": "combined ratio MISSING: sottoscrizione non valutabile", "variant": variant}
        bear = base * 0.75 if g > 0 else base * 0.80
        bull = base * 1.30
        dil = E._required_dilution(c)
        if dil is None:
            return None, {"gate": "share_change MISSING/CONFLICTING", "variant": variant}
        owner = earnings
        exp_ret = owner / mc + min(g, 0.10) - max(0.0, dil)
    elif variant == "IOS_REIT":
        affo = c.get("affo")
        if affo in (None, E.NA, E.CONFLICTING):
            return None, {"gate": "AFFO MISSING: FFO e capex di manutenzione non separati", "variant": variant}
        g = c.get("revenue_cagr3")
        g = 0.0 if g in (None, E.NA, E.CONFLICTING) else max(0.0, min(g, 0.06))
        base = E.two_stage_dcf(affo, g, 5, 0.020, r)
        bear = E.two_stage_dcf(affo, max(0.0, g - 0.03), 5, 0.010, r + 0.01)
        bull = E.two_stage_dcf(affo, g + 0.02, 5, 0.025, r - 0.005)
        dil = E._required_dilution(c)
        if dil is None:
            return None, {"gate": "share_change MISSING/CONFLICTING", "variant": variant}
        owner = affo
        exp_ret = owner / mc + min(g, 0.06) - max(0.0, dil)
    else:
        ocf, capex, sbc = c.get("ocf"), c.get("capex"), c.get("sbc")
        if ocf in (None, E.NA, E.CONFLICTING):
            return None, {"gate": "cassa operativa MISSING/CONFLICTING", "variant": variant}
        if capex in (None, E.NA, E.CONFLICTING):
            return None, {"gate": "capex MISSING/CONFLICTING", "variant": variant}
        if sbc in (None, E.NA, E.CONFLICTING):
            return None, {"gate": "SBC MISSING/CONFLICTING", "variant": variant}
        dil = E._required_dilution(c)
        if dil is None:
            return None, {"gate": "share_change MISSING/CONFLICTING", "variant": variant}
        owner = ocf - capex - sbc
        g = E.guarded_per_share_growth(c.get("revenue_cagr3"), c.get("fcf_per_share_cagr3"))
        if g is None:
            return None, {"gate": "guarded growth inputs MISSING/CONFLICTING", "variant": variant,
                          "growth_policy": E.GROWTH_POLICY}
        dcf_g = min(g, 0.12)
        base = E.two_stage_dcf(owner, dcf_g, 5, 0.025, r)
        bear = E.two_stage_dcf(owner, max(0.0, dcf_g - 0.04), 5, 0.015, r + 0.01)
        bull = E.two_stage_dcf(owner, dcf_g + 0.03, 5, 0.030, r - 0.005)
        exp_ret = owner / mc + g - max(0.0, dil)

    mos = base / mc - 1
    up, down = bull / mc - 1, 1 - bear / mc
    unit = soft_unit if soft else clip_unit
    def sc(x, lo, hi, p): return unit((x - lo) / (hi - lo)) * p
    hurdle = c.get("hurdle", 0.12)
    parts = dict(exp_ret=sc(exp_ret, 0.04, 0.16, 30), mos=sc(mos, -0.30, 0.60, 25),
                 asym=sc(up - max(down, 0), 0.0, 1.5, 20), bqs=bqs_score / 100 * 15,
                 excess=sc(exp_ret - hurdle, -0.06, 0.06, 10))
    s = parts["exp_ret"] + parts["mos"] + parts["asym"] + parts["bqs"] + parts["excess"]
    extra = dict(growth_policy=E.GROWTH_POLICY) if variant == "IOS_GENERAL" else {}
    return round(s, 1), dict(variant=variant, r=r, **extra, leverage_input=lev_in, leverage_status=lev_status,
                             exp_ret=exp_ret, mos=mos, up=up, down=down, owner_yield=owner / mc,
                             parts=parts, ios_unrounded=s)


# ------------------------------------------------------------------ wiring
def shadow_components(pipe, *, soft: bool, lease: bool):
    comp = pipe.load_components()  # verifica hash dei moduli congelati
    engine, adapter = comp["engine"], comp["adapter"]
    eng = types.ModuleType("v42_engine_shadow_proxy")
    eng.__dict__.update({k: v for k, v in engine.__dict__.items() if not k.startswith("__")})
    eng.ios = lambda c, score, cov: shadow_ios(engine, c, score, cov, soft=soft, lease=lease)
    ad = types.ModuleType("v42_adapter_shadow_proxy")
    ad.__dict__.update({k: v for k, v in adapter.__dict__.items() if not k.startswith("__")})
    def derive(row, _eng):
        c = adapter.derive(row, engine)
        c["_shadow_leverage"] = lease_adjusted_leverage(row, c.get("net_debt_to_ocf"), engine)
        return c
    ad.derive = derive
    out = dict(comp); out["engine"] = eng; out["adapter"] = ad
    return out, engine, adapter


def read_json_any(path: Path) -> bytes:
    raw = path.read_bytes()
    return gzip.decompress(raw) if path.suffix == ".gz" else raw


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(description="IOS shadow v0.1: corsa ombra di ricerca, mai produzione.")
    p.add_argument("--candidate", required=True)
    p.add_argument("--evidence", required=True)
    p.add_argument("--registry", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--no-soft", action="store_true")
    p.add_argument("--no-lease", action="store_true")
    a = p.parse_args(argv)
    pipe = load_pipeline()
    raw = read_json_any(Path(a.candidate))
    ev_raw, reg_raw = Path(a.evidence).read_bytes(), Path(a.registry).read_bytes()
    comp, _, _ = shadow_components(pipe, soft=not a.no_soft, lease=not a.no_lease)
    result = pipe.run(pipe.read_candidate(raw), json.loads(ev_raw), components=comp,
                      economic_registry=json.loads(reg_raw)["records"])
    result["pipeline_version"] = pipe.PIPELINE_VERSION + "+" + SHADOW_VERSION
    result["shadow"] = dict(version=SHADOW_VERSION, soft_saturation=not a.no_soft, lease_leverage=not a.no_lease,
                            tail_a=TAIL_A, production=False, promoted=False,
                            pipeline_sha256=_sha(PIPELINE_PATH.read_bytes()), module_sha256=_sha(Path(__file__).read_bytes()))
    result["inputs"] = dict(candidate_sha256=_sha(raw), evidence_sha256=_sha(ev_raw), registry_sha256=_sha(reg_raw))
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    payload = pipe.canonical_json(result)
    (out / "shadow_run.json").write_bytes(payload)
    print("SHADOW_RUN_SHA256=" + _sha(payload))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

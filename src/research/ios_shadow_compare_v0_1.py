#!/usr/bin/env python3
"""Confronto deterministico IOS congelato vs IOS SHADOW v0.1 sugli stessi input DATA36.

Esegue in memoria: (1) controllo di equivalenza (ombra con S1/S2 spente == motore congelato su
ogni riga e corsa integrata identica a quella depositata, a meno dei campi di versione);
(2) corsa integrata ombra; (3) tabelle per i titoli richiesti, sensibilita' al prezzo,
correlazione di rango con i margini dei Decision Gate (5 punti: solo indicativa), cambi di coda.
Nessun accesso di rete, nessun orologio.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import io
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ios_shadow_v0_1 as sh  # noqa: E402

FOCUS = ["SYF", "AMP", "MGM", "INTU", "FISV", "CHTR"]
SENS_TICKERS = ["CHTR", "MGM", "INTU", "FISV"]
SENS_FACTORS = [0.73, 0.90, 1.00, 1.10, 1.27]
# Decision Gate 05/12/2026 e 02/12/2026 (docs del Project): margine di sicurezza dichiarato dal Gate.
# Dati esterni al modello, usati SOLO per una correlazione indicativa a 5 punti.
GATE_MOS = {"SYF": 0.175, "AMP": 0.02, "MGM": 0.05, "INTU": 0.18, "FISV": 0.16}
GATE_PRICE = {"SYF": 72.25, "AMP": 504.79, "MGM": 32.77, "INTU": 276.65, "FISV": 54.01}


def spearman(xs, ys):
    def ranks(v):
        order = sorted(range(len(v)), key=lambda i: v[i])
        r = [0.0] * len(v); i = 0
        while i < len(order):
            j = i
            while j + 1 < len(order) and v[order[j + 1]] == v[order[i]]:
                j += 1
            for k in range(i, j + 1):
                r[order[k]] = (i + j) / 2 + 1
            i = j + 1
        return r
    rx, ry = ranks(xs), ranks(ys)
    mx, my = sum(rx) / len(rx), sum(ry) / len(ry)
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    den = (sum((a - mx) ** 2 for a in rx) * sum((b - my) ** 2 for b in ry)) ** 0.5
    return None if den == 0 else num / den


def strip_versions(run):
    run = json.loads(json.dumps(run))
    for k in ("pipeline_version", "inputs", "shadow"):
        run.pop(k, None)
    return run


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--candidate", required=True)
    p.add_argument("--evidence", required=True)
    p.add_argument("--registry", required=True)
    p.add_argument("--frozen-run", required=True, help="integrated_run.json(.gz) depositato per DATA36")
    p.add_argument("--out", required=True)
    a = p.parse_args(argv)
    pipe = sh.load_pipeline()
    raw = sh.read_json_any(Path(a.candidate))
    ev, reg = json.loads(Path(a.evidence).read_bytes()), json.loads(Path(a.registry).read_bytes())["records"]
    rows = pipe.read_candidate(raw)
    frozen_raw = sh.read_json_any(Path(a.frozen_run))
    frozen_run = json.loads(frozen_raw)

    # --- corsa congelata riprodotta + equivalenza
    orig = pipe.run(rows, ev, economic_registry=reg)
    orig_bytes = pipe.canonical_json({**orig, "inputs": frozen_run["inputs"]})
    reproduced = sh._sha(orig_bytes) == sh._sha(frozen_raw)
    comp_eq, engine, adapter = sh.shadow_components(pipe, soft=False, lease=False)
    eq_run = pipe.run(rows, ev, components=comp_eq, economic_registry=reg)
    equivalent_run = strip_versions(eq_run) == strip_versions(orig)

    comp_sh, _, _ = sh.shadow_components(pipe, soft=True, lease=True)
    shadow = pipe.run(rows, ev, components=comp_sh, economic_registry=reg)
    comp_s1, _, _ = sh.shadow_components(pipe, soft=True, lease=False)
    s1only = pipe.run(rows, ev, components=comp_s1, economic_registry=reg)
    comp_s2, _, _ = sh.shadow_components(pipe, soft=False, lease=True)
    s2only = pipe.run(rows, ev, components=comp_s2, economic_registry=reg)

    # --- dettaglio per riga (stessi c del motore: BR-09 applicato come nella pipeline)
    by_key = {r["ticker"]: r for r in rows}
    O = {r["entity_key"]: r for r in orig["results"]}
    Sx = {r["entity_key"]: r for r in shadow["results"]}
    S1 = {r["entity_key"]: r for r in s1only["results"]}
    S2 = {r["entity_key"]: r for r in s2only["results"]}

    def ctx(key):
        row = by_key[key]
        c = adapter.derive(row, engine)
        pipe.restore_growth_guard_inputs(c, row)
        if pipe.MIXED_BASIS_SUFFIX in (row.get("data_quality_flags") or ""):
            c["reinvestment_rate"] = None
        br09 = pipe.classify_entity(row, c["module"], (ev["entities"].get(key) or {}).get("br09"), comp_eq["classifier"])
        c["module"] = br09["final_module"]
        for n, v in br09["kpis"].items():
            c[n] = v
        c["_shadow_leverage"] = sh.lease_adjusted_leverage(row, c.get("net_debt_to_ocf"), engine)
        return c

    row_mismatch = 0
    sat_rows = 0
    calc = 0
    detail = {}
    for key in sorted(by_key):
        c = ctx(key)
        score = O[key]["bqs"]; cov = O[key]["bqs_coverage_pct"]
        fo, _ = engine.ios(c, score, cov)
        fe, de = sh.shadow_ios(engine, c, score, cov, soft=False, lease=False)
        if fo != fe:
            row_mismatch += 1
        if fo is not None:
            calc += 1
            if abs(fo - (85 + score * 0.15)) < 0.051:
                sat_rows += 1
        fs, ds = sh.shadow_ios(engine, c, score, cov, soft=True, lease=True)
        detail[key] = (c, score, cov, de, ds)

    def ser(d):
        if not d or "parts" not in d:
            return d
        return dict(r=d["r"], leverage_input=d["leverage_input"], leverage_status=d["leverage_status"],
                    exp_ret=round(d["exp_ret"], 4), mos=round(d["mos"], 4), up=round(d["up"], 4), down=round(d["down"], 4),
                    owner_yield=round(d["owner_yield"], 4), parts={k: round(v, 3) for k, v in d["parts"].items()})

    focus = []
    for t in FOCUS:
        c, score, cov, de, ds = detail[t]
        focus.append(dict(ticker=t, module=O[t]["module_final"], bqs=score, price_data36=sh._num(by_key[t]["market_price"]),
                          ios_frozen=O[t]["ios"], ios_shadow=Sx[t]["ios"], ios_s1_only=S1[t]["ios"], ios_s2_only=S2[t]["ios"],
                          lane_v_rank_frozen=O[t].get("lane_v_rank"), lane_v_rank_shadow=Sx[t].get("lane_v_rank"),
                          queue_rank_frozen=O[t].get("queue_rank"), queue_rank_shadow=Sx[t].get("queue_rank"),
                          lane_frozen=O[t].get("selection_lane"), lane_shadow=Sx[t].get("selection_lane"),
                          saturated_frozen=(O[t]["ios"] is not None and abs(O[t]["ios"] - (85 + score * 0.15)) < 0.051),
                          lease_leverage=c["_shadow_leverage"], operating_lease_liabilities=sh._num(by_key[t]["operating_lease_liabilities"]),
                          net_debt_to_ocf_frozen=c.get("net_debt_to_ocf"),
                          detail_frozen=ser(de), detail_shadow=ser(ds),
                          gate_mos=GATE_MOS.get(t), gate_price=GATE_PRICE.get(t)))

    # --- sensibilita' al prezzo (fondamentali costanti: si scala solo market_cap)
    sens = []
    for t in SENS_TICKERS:
        c, score, cov, _, _ = detail[t]
        line = dict(ticker=t, frozen={}, shadow={})
        for f in SENS_FACTORS:
            cc = dict(c); cc["market_cap"] = c["market_cap"] * f
            line["frozen"][f"{f:.2f}"] = engine.ios(cc, score, cov)[0]
            v, d = sh.shadow_ios(engine, cc, score, cov, soft=True, lease=True)
            line["shadow"][f"{f:.2f}"] = round(d["ios_unrounded"], 2) if v is not None else None
        fz, sv = [line["frozen"][f"{f:.2f}"] for f in SENS_FACTORS], [line["shadow"][f"{f:.2f}"] for f in SENS_FACTORS]
        line["frozen_strictly_decreasing"] = all(x > y for x, y in zip(fz, fz[1:]))
        line["shadow_strictly_decreasing"] = all(x > y for x, y in zip(sv, sv[1:]))
        sens.append(line)

    # --- monotonia su tutto l'universo calcolabile (+10% di prezzo)
    mono = dict(rows=0, frozen_unchanged_at_plus10=0, shadow_not_decreasing_at_plus10=0)
    for key, (c, score, cov, de, ds) in detail.items():
        if "parts" not in ds:
            continue
        mono["rows"] += 1
        cc = dict(c); cc["market_cap"] = c["market_cap"] * 1.10
        if engine.ios(cc, score, cov)[0] == engine.ios(c, score, cov)[0]:
            mono["frozen_unchanged_at_plus10"] += 1
        if sh.shadow_ios(engine, cc, score, cov)[1]["ios_unrounded"] >= ds["ios_unrounded"]:
            mono["shadow_not_decreasing_at_plus10"] += 1

    # --- correlazione con i Gate (5 punti)
    g = [t for t in FOCUS if t in GATE_MOS]
    corr = dict(n=len(g), note="5 osservazioni: indicativo, non validazione",
                spearman_gate_mos_vs_ios_frozen=spearman([GATE_MOS[t] for t in g], [O[t]["ios"] for t in g]),
                spearman_gate_mos_vs_ios_shadow=spearman([GATE_MOS[t] for t in g], [Sx[t]["ios"] for t in g]),
                spearman_gate_mos_vs_model_mos=spearman([GATE_MOS[t] for t in g], [detail[t][3]["mos"] for t in g]),
                model_mos={t: round(detail[t][3]["mos"], 4) for t in g}, gate_mos=GATE_MOS)

    # --- coda e Lane
    def top(run, n):
        ranked = sorted((r for r in run["results"] if r.get("lane_v_rank")), key=lambda r: r["lane_v_rank"])
        return [(r["entity_key"], r["ios"], r["bqs"]) for r in ranked[:n]]
    qo = [(q["entity_key"], q["selection_lane"]) for q in orig["deep_dive_queue"]]
    qs = [(q["entity_key"], q["selection_lane"]) for q in shadow["deep_dive_queue"]]
    so, ss = {k for k, _ in qo}, {k for k, _ in qs}
    lane_change = sorted(k for k in so & ss if dict(qo)[k] != dict(qs)[k])
    ios_changed = sum(1 for k in O if O[k]["ios"] != Sx[k]["ios"])
    r_changed = sorted(k for k, (c, score, cov, de, ds) in detail.items()
                       if "parts" in de and "parts" in ds and de["r"] != ds["r"])
    lev_status = {}
    for key, (c, *_rest) in detail.items():
        st = c["_shadow_leverage"]["status"]
        if O[key]["ios"] is not None:
            lev_status[st] = lev_status.get(st, 0) + 1
    report = dict(
        schema="ios_shadow_v0_1_compare_v1", shadow_version=sh.SHADOW_VERSION, production=False, promoted=False,
        inputs=dict(candidate_sha256=sh._sha(raw), evidence_sha256=sh._sha(Path(a.evidence).read_bytes()),
                    registry_sha256=sh._sha(Path(a.registry).read_bytes()), frozen_run_sha256=sh._sha(frozen_raw)),
        checks=dict(frozen_run_reproduced_byte_identical=reproduced, shadow_off_equals_frozen_run=equivalent_run,
                    per_row_ios_mismatch_shadow_off_vs_engine=row_mismatch),
        saturation=dict(calculable_rows=calc, rows_at_85_plus_015_bqs=sat_rows),
        monotonicity_plus10=mono,
        ios_changed_rows=ios_changed, discount_rate_changed_by_lease=r_changed,
        lease_leverage_status_counts_calculable=dict(sorted(lev_status.items())),
        focus=focus, sensitivity=sens, gate_correlation=corr,
        top20_frozen=top(orig, 20), top20_shadow=top(shadow, 20), top20_s1_only=top(s1only, 20),
        queue_frozen=qo, queue_shadow=qs, queue_exits=sorted(so - ss), queue_entries=sorted(ss - so),
        queue_lane_changes=lane_change,
        top10_lane_v_frozen=[k for k, *_ in top(orig, 10)], top10_lane_v_shadow=[k for k, *_ in top(shadow, 10)],
    )
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    payload = pipe.canonical_json(report)
    (out / "IOS_SHADOW_COMPARE.json").write_bytes(payload)
    buf = io.StringIO(newline="")
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["ticker", "bqs", "ios_frozen", "ios_shadow", "lane_v_rank_frozen", "lane_v_rank_shadow",
                "queue_rank_frozen", "queue_rank_shadow", "lane_frozen", "lane_shadow"])
    for key in sorted(O):
        w.writerow([key, O[key]["bqs"], O[key]["ios"], Sx[key]["ios"], O[key].get("lane_v_rank"), Sx[key].get("lane_v_rank"),
                    O[key].get("queue_rank"), Sx[key].get("queue_rank"), O[key].get("selection_lane"), Sx[key].get("selection_lane")])
    (out / "IOS_SHADOW_RANKS.csv").write_text(buf.getvalue())
    shadow["pipeline_version"] = pipe.PIPELINE_VERSION + "+" + sh.SHADOW_VERSION
    (out / "shadow_integrated_run.json.gz").write_bytes(gzip.compress(pipe.canonical_json(shadow), compresslevel=9, mtime=0))
    print("COMPARE_SHA256=" + sh._sha(payload))
    print(json.dumps(report["checks"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

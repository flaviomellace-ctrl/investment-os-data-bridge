#!/usr/bin/env python3
"""PRE-CHECK v0.1 (proposta, NON adottata) — controllo rapido prima del Decision Gate. Investment OS, 05/12/2026.

Soglie fissate prima del calcolo sull'universo, derivate da regole gia' approvate (non ottimizzate sui dati):
 T1 rendimento owner earnings >= 8%  (= soglia IPS 12% meno 4% di crescita prudente, la stessa usata nei Gate)
    non finanziarie: OE = cassa operativa - capex - SBC (ultimo esercizio) / capitalizzazione
    finanziarie (SIC 6000-6797): utile netto / capitalizzazione
 T2 leva con affitti <= 4,0 anni di cassa operativa: (debito - cassa + passivita' per leasing operativi) / cassa operativa
    (solo non finanziarie; ~3,5x EBITDA, la zona in cui le agenzie declassano; leasing MISSING -> T2 calcolato senza e segnato)
 T3 tendenza: utile operativo (finanziarie: utile netto) ultimo esercizio >= 80% di due esercizi prima
    (se FY-2 manca si usa FY-1; se mancano entrambi -> MISSING)
 T4 (solo per il titolo proposto al Gate): campanello EARLY WARNING non GIALLO/ROSSO per TRIM_DETERIORO,
    oppure esaminato prima di avviare il Gate.
Esito: PASSA solo se T1, T2 e T3 sono tutti superati; un dato MISSING non fa passare (Costituzione par. 5).
REIT (SIC 6798) = NOT_APPLICABLE (serve l'AFFO). Nessun ordine, nessun punteggio modificato.
Uso: precheck_v0_1.py CANDIDATO.csv OUT.csv
"""
import csv, sys

def f(x):
    try: return float(x) if x not in ('', None) else None
    except ValueError: return None

def check(r):
    sic = f(r.get('sic')); fin = sic is not None and 6000 <= sic <= 6797
    if sic == 6798: return dict(esito='NOT_APPLICABLE', nota='REIT')
    mc = f(r['market_cap']); ocf, capex, sbc = f(r['annual_operating_cash_flow']), f(r['annual_capex']), f(r['annual_sbc'])
    ni = f(r['annual_net_income'])
    out = dict(finanziaria=fin)
    if not mc: return dict(out, esito='MISSING', nota='capitalizzazione')
    if fin:
        out['t1'] = None if ni is None else ni / mc
    else:
        out['t1'] = None if None in (ocf, capex, sbc) else (ocf - capex - sbc) / mc
    if fin:
        out['t2'] = 'NA'
    else:
        debt, cash, lease = f(r['annual_debt']), f(r['annual_cash']), f(r['operating_lease_liabilities'])
        if None in (debt, cash) or not ocf or ocf <= 0: out['t2'] = None
        else:
            out['t2'] = (debt - cash + (lease or 0)) / ocf
            out['leasing'] = 'MISSING' if lease is None else 'PRESENT'
    key = 'net_income' if fin else 'operating_income'
    cur = f(r[f'annual_{key}']); base = f(r.get(f'fy_minus_2_{key}')) ; basis = 'FY-2'
    if base is None: base, basis = f(r.get(f'prior_{key}')), 'FY-1'
    out['t3'] = None if (cur is None or base is None or base <= 0) else cur / base
    out['t3_base'] = basis
    p1 = out['t1'] is not None and out['t1'] >= 0.08
    p2 = out['t2'] == 'NA' or (out['t2'] is not None and out['t2'] <= 4.0)
    p3 = out['t3'] is not None and out['t3'] >= 0.80
    miss = out['t1'] is None or out['t2'] is None or out['t3'] is None
    out['esito'] = 'PASSA' if (p1 and p2 and p3) else ('MISSING' if miss and not ((out['t1'] is not None and not p1) or (out['t2'] not in (None,'NA') and not p2) or (out['t3'] is not None and not p3)) else 'NON PASSA')
    out['falliti'] = ','.join(k for k, ok in (('T1', p1), ('T2', p2), ('T3', p3)) if not ok)
    return out

if __name__ == '__main__':
    rows = list(csv.DictReader(open(sys.argv[1], newline='')))
    res = []
    for r in rows:
        c = check(r)
        fmt = lambda v: '' if v is None else (v if isinstance(v, str) else round(v, 4))
        res.append(dict(ticker=r['ticker'], nome=r.get('name', ''), sic=r.get('sic', ''), prezzo=r['market_price'],
                        esito=c['esito'], falliti=c.get('falliti', c.get('nota', '')), t1_rendimento_oe=fmt(c.get('t1')),
                        t2_leva_con_affitti=fmt(c.get('t2')), leasing=c.get('leasing', ''), t3_tendenza_utile=fmt(c.get('t3')),
                        t3_base=c.get('t3_base', ''), finanziaria=c.get('finanziaria', '')))
    res.sort(key=lambda x: (x['esito'] != 'PASSA', -(x['t1_rendimento_oe'] if isinstance(x['t1_rendimento_oe'], float) else -9)))
    with open(sys.argv[2], 'w', newline='') as fo:
        w = csv.DictWriter(fo, fieldnames=list(res[0])); w.writeheader(); w.writerows(res)

#!/usr/bin/env python3
"""Compare two integrated runs (research): queue, IOS/BQS and lane ranks per entity. No scoring of its own."""
import csv, json, sys
from pathlib import Path


def load(p):
    run = json.loads(Path(p).read_text())
    return run, {r['entity_key']: r for r in run['results']}


def main(old_p, new_p, cand_p, out_dir):
    old, o = load(old_p); new, n = load(new_p)
    price = {r['ticker']: r['market_price'] for r in csv.DictReader(open(cand_p, newline=''))}
    od = Path(out_dir); od.mkdir(parents=True, exist_ok=True)
    rows = []
    for k, r in n.items():
        p = o.get(k, {})
        rows.append(dict(entity=k, queue_rank_new=r.get('queue_rank', ''), queue_rank_old=p.get('queue_rank', ''),
                         lane_new=r.get('selection_lane', ''), lane_v_rank_new=r.get('lane_v_rank', ''), lane_v_rank_old=p.get('lane_v_rank', ''),
                         lane_i_rank_new=r.get('lane_i_rank', ''), ios_new=r['ios'], ios_old=p.get('ios'), bqs=r['bqs'],
                         bqs_confidence=r['bqs_confidence'], module=r['module_final'], ios_gate=r['ios_gate'],
                         data_conflict=r['data_conflict'], market_price_new=price.get(k, ''),
                         action=r['decision']['action'], reasons=';'.join(r['decision']['unresolved_reasons'])))
    rows.sort(key=lambda x: (x['queue_rank_new'] == '', x['queue_rank_new'] or 0, -(x['ios_new'] or -1)))
    with open(od / 'QUEUE_AND_RANKS.csv', 'w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
    summ = dict(old_queue=[q['entity_key'] for q in old['deep_dive_queue']], new_queue=[(q['entity_key'], q['selection_lane']) for q in new['deep_dive_queue']],
                top30_lane_v=[(r['entity'], r['ios_new'], r['bqs']) for r in sorted([x for x in rows if x['lane_v_rank_new'] != ''], key=lambda x: x['lane_v_rank_new'])[:30]],
                ios_gate_counts_new=new['ios_gate_counts'], ios_gate_counts_old=old['ios_gate_counts'])
    (od / 'queue_compare.json').write_text(json.dumps(summ, indent=1))
    print(json.dumps(summ, indent=1))


if __name__ == '__main__':
    main(*sys.argv[1:5])

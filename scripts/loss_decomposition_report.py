"""全链路损耗分解只读报告 (RFC-239 / DEB-20270101-chain-architecture-review).

回答「钱亏在哪一环」：按 DA/EXT/其他与 exit_reason 分桶的毛/费/净、日聚类 t 与 MDE80、
最大亏损桶的「入场偏移 vs 持有路径 vs 费用」分解、计划价 join 覆盖率、
入场追价与净 bps 的相关性（描述性，非因果）、最低佣金对名义额的侵蚀。

口径：PLAYBOOK_SIM 已平仓、exit_price>0、净额已知、exclusion_reason 为空；
bps = Σ净 / Σ入场名义 × 1e4；按 ET trade_date 聚类。EXT 指令仅为记录投影，
本报告计划价 join 仍只认 metadata.playbook_instruction_id，不按 decision_id 反挂 DA 计划。
只读（mode=ro + query_only），不写库不推送。

用法：PYTHONPATH=. venv/bin/python scripts/loss_decomposition_report.py --days 90 --out /tmp/loss.json
"""
from __future__ import annotations

import argparse
import json
import math
import sqlite3
import statistics
from collections import defaultdict
from pathlib import Path


def run(db_path: Path, days: int = 90) -> dict:
    conn = sqlite3.connect(Path(db_path).resolve().as_uri() + '?mode=ro', uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA query_only=ON')

    max_date = conn.execute('SELECT MAX(trade_date) FROM trade_records').fetchone()[0]
    start_date = conn.execute("SELECT date(?, ?)", (max_date, f'-{int(days)} days')).fetchone()[0]
    base_where = """
    source_type='PLAYBOOK_SIM'
    AND trade_date >= ?
    AND exit_price > 0
    AND COALESCE(pnl_net, realized_pnl) IS NOT NULL
    AND COALESCE(json_extract(metadata_json,'$.exclusion_reason'),'')=''
    """
    rows = []
    for r in conn.execute(f"""
    SELECT t.id, t.trade_date, t.symbol, t.direction, t.entry_time, t.exit_time,
           t.entry_price, t.exit_price, t.quantity, t.realized_pnl, t.fees_est,
           t.pnl_net, t.fees_source, t.exit_reason, t.holding_hours, t.mfe_pct,
           t.mae_pct, t.decision_id, t.metadata_json, t.data_quality,
           pi.id pi_id, pi.date pi_date, pi.symbol pi_symbol, pi.direction pi_direction,
           pi.entry_price pi_entry_price, pi.stop_loss pi_stop_loss,
           pi.take_profit pi_take_profit, pi.risk_reward pi_risk_reward,
           pi.raw_instruction_json
    FROM trade_records t
    LEFT JOIN playbook_instructions pi
      ON pi.id=CAST(json_extract(t.metadata_json,'$.playbook_instruction_id') AS INTEGER)
    WHERE t.source_type='PLAYBOOK_SIM'
    AND t.trade_date >= ?
    AND t.exit_price > 0
    AND COALESCE(t.pnl_net, t.realized_pnl) IS NOT NULL
    AND COALESCE(json_extract(t.metadata_json,'$.exclusion_reason'),'')=''
    ORDER BY t.trade_date, t.id
    """, (start_date,)):
        d = dict(r)
        try:
            m = json.loads(d.pop('metadata_json') or '{}')
        except Exception:
            m = {}
        d['metadata'] = m
        did = d.get('decision_id') or m.get('decision_id') or ''
        d['effective_decision_id'] = did
        d['source'] = 'DA' if did.startswith('DA-') else ('EXT' if did.startswith('EXT') else 'OTHER')
        d['notional'] = (d.get('entry_price') or 0) * (d.get('quantity') or 0)
        d['gross'] = d.get('realized_pnl')
        d['fees'] = d.get('fees_est')
        d['net'] = (d.get('pnl_net') if d.get('pnl_net') is not None else
                    (d.get('realized_pnl') - d.get('fees_est')
                     if d.get('realized_pnl') is not None and d.get('fees_est') is not None else None))
        d['net_bps_row'] = d['net'] / d['notional'] * 1e4 if d['notional'] > 0 and d['net'] is not None else None
        raw = {}
        try:
            raw = json.loads(d.get('raw_instruction_json') or '{}')
        except Exception:
            pass
        d['planned_entry'] = raw.get('planned_entry')
        if d['planned_entry'] is None:
            d['planned_entry'] = raw.get('entry_price')
        try:
            d['planned_entry'] = float(d['planned_entry']) if d['planned_entry'] is not None else None
        except (TypeError, ValueError):
            d['planned_entry'] = None
        expected_pi_direction = 'BUY' if d['direction'] == 'LONG' else 'SELL_SHORT'
        d['identity_ok'] = bool(d.get('pi_id') is not None and d['symbol'] == d.get('pi_symbol')
                                and expected_pi_direction == d.get('pi_direction'))
        if d['planned_entry'] and d['planned_entry'] > 0 and d['identity_ok']:
            sign = 1 if d['direction'] == 'LONG' else -1
            d['chase_bps'] = sign * (d['entry_price'] - d['planned_entry']) / d['planned_entry'] * 1e4
            d['entry_cost'] = sign * (d['entry_price'] - d['planned_entry']) * d['quantity']
            d['gross_at_plan'] = d['gross'] + d['entry_cost'] if d['gross'] is not None else None
        else:
            d['chase_bps'] = None
            d['entry_cost'] = None
            d['gross_at_plan'] = None
        rows.append(d)

    excluded_n = conn.execute(f"""
    SELECT COUNT(*) FROM trade_records
    WHERE source_type='PLAYBOOK_SIM' AND trade_date>=? AND exit_price>0
    AND COALESCE(pnl_net,realized_pnl) IS NOT NULL
    AND COALESCE(json_extract(metadata_json,'$.exclusion_reason'),'')<>''
    """, (start_date,)).fetchone()[0]


    def fmean(xs):
        xs = [x for x in xs if x is not None]
        return statistics.mean(xs) if xs else None


    def fmedian(xs):
        xs = [x for x in xs if x is not None]
        return statistics.median(xs) if xs else None


    def safe_sum(xs):
        xs = [x for x in xs if x is not None]
        return sum(xs) if xs else None


    def stats(rs):
        n = len(rs)
        known = [x for x in rs if x['net'] is not None]
        notional = sum(x['notional'] for x in known)
        gross = safe_sum([x['gross'] for x in known])
        fees = safe_sum([x['fees'] for x in known])
        net = safe_sum([x['net'] for x in known])
        by_day = defaultdict(lambda: [0.0, 0.0])
        for x in rs:
            if x['net'] is not None:
                by_day[x['trade_date']][0] += x['net']
                by_day[x['trade_date']][1] += x['notional']
        daily = [v[0] / v[1] * 1e4 for v in by_day.values() if v[1] > 0]
        day_mean = day_sd = day_t = mde80 = ci_lo = ci_hi = None
        if len(daily) >= 2:
            day_mean = statistics.mean(daily)
            day_sd = statistics.stdev(daily)
            se = day_sd / math.sqrt(len(daily))
            day_t = day_mean / se if se > 0 else None
            mde80 = 2.8016 * se
            ci_lo, ci_hi = day_mean - 1.2816 * se, day_mean + 1.2816 * se
        return {
            'n': n, 'known_net_n': len(known), 'notional': notional, 'gross': gross, 'fees': fees, 'net': net,
            'gross_bps': gross / notional * 1e4 if gross is not None and notional else None,
            'fee_bps': fees / notional * 1e4 if fees is not None and notional else None,
            'net_bps': net / notional * 1e4 if net is not None and notional else None,
            'net_per_trade': net / len(known) if net is not None and known else None,
            'win_pct': sum(x['net'] > 0 for x in known) / len(known) * 100 if known else None,
            'dead_pct': sum(x['mfe_pct'] is not None and x['mfe_pct'] < .3 for x in rs) / n * 100 if n else None,
            'mfe_missing_n': sum(x['mfe_pct'] is None for x in rs),
            'gross_missing_n': sum(x['gross'] is None for x in rs),
            'fees_missing_n': sum(x['fees'] is None for x in rs),
            'net_missing_n': sum(x['net'] is None for x in rs),
        # bps/胜率只用净额已知行（条件样本，可双向偏移）；未知行的毛额单列，
        # 让读者判断被排除部分的方向，而不是静默当作不存在。
        'net_unknown_gross_sum': safe_sum([x['gross'] for x in rs if x['net'] is None]),
        'net_unknown_notional': safe_sum([x['notional'] for x in rs if x['net'] is None]),
            'days': len(daily), 'daily_mean_bps': day_mean, 'daily_sd_bps': day_sd,
            'daily_t': day_t, 'mde80_bps': mde80, 'ci80': [ci_lo, ci_hi],
            'median_holding_hours': fmedian([x['holding_hours'] for x in rs]),
            'median_mfe_pct': fmedian([x['mfe_pct'] for x in rs]),
            'median_mae_pct': fmedian([x['mae_pct'] for x in rs]),
        }

    out = {'window': {'start': start_date, 'end': max_date, 'n': len(rows), 'excluded_n': excluded_n}}
    out['overall'] = stats(rows)
    out['by_source'] = {s: stats([x for x in rows if x['source'] == s]) for s in ('DA', 'EXT', 'OTHER')}
    out['decision_prefixes'] = {}
    for x in rows:
        if x['source'] == 'OTHER':
            k = (x['effective_decision_id'] or '<empty>').split('-')[0][:50]
            out['decision_prefixes'][k] = out['decision_prefixes'].get(k, 0) + 1

    exit_groups = defaultdict(list)
    for x in rows:
        exit_groups[x['exit_reason'] or '<NULL>'].append(x)
    out['by_exit'] = {k: stats(v) for k, v in sorted(exit_groups.items(), key=lambda kv: safe_sum([x['net'] for x in kv[1]]) or 0)}
    out['by_source_exit'] = {}
    for s in ('DA', 'EXT', 'OTHER'):
        out['by_source_exit'][s] = {k: stats([x for x in v if x['source'] == s]) for k, v in exit_groups.items() if any(x['source'] == s for x in v)}

    if exit_groups:
        largest = min(exit_groups, key=lambda k: safe_sum([x['net'] for x in exit_groups[k]]) or 0)
        lrs = exit_groups[largest]
    else:
        largest, lrs = None, []
    matched_lrs = [x for x in lrs if x['chase_bps'] is not None]
    out['largest_exit_decomp'] = {
        'exit_reason': largest,
        'all': stats(lrs),
        'matched_planned': {
            **stats(matched_lrs),
            'coverage_pct': len(matched_lrs) / len(lrs) * 100 if lrs else None,
            'median_chase_bps': fmedian([x['chase_bps'] for x in matched_lrs]),
            'entry_offset_cost': safe_sum([x['entry_cost'] for x in matched_lrs]),
            'gross_at_plan': safe_sum([x['gross_at_plan'] for x in matched_lrs]),
            'net_at_plan': (safe_sum([x['gross_at_plan'] for x in matched_lrs]) or 0) - (safe_sum([x['fees'] for x in matched_lrs]) or 0) if matched_lrs else None,
            'exit_slippage_n': sum(x['metadata'].get('exit_slippage_bps') is not None for x in matched_lrs),
            'median_exit_slippage_bps': fmedian([x['metadata'].get('exit_slippage_bps') for x in matched_lrs]),
        },
        'dead': stats([x for x in lrs if x['mfe_pct'] is not None and x['mfe_pct'] < .3]),
        'alive': stats([x for x in lrs if x['mfe_pct'] is not None and x['mfe_pct'] >= .3]),
    }

    join_coverage = {}
    for s in ('ALL', 'DA', 'EXT', 'OTHER'):
        rs = rows if s == 'ALL' else [x for x in rows if x['source'] == s]
        joined = [x for x in rs if x['pi_id'] is not None]
        valid = [x for x in joined if x['identity_ok']]
        planned = [x for x in valid if x['chase_bps'] is not None]
        join_coverage[s] = {
            'n': len(rs), 'metadata_id_n': sum(x['metadata'].get('playbook_instruction_id') is not None for x in rs),
            'joined_n': len(joined), 'identity_ok_n': len(valid), 'planned_n': len(planned),
            'join_coverage_pct': len(joined) / len(rs) * 100 if rs else None,
            'planned_coverage_pct': len(planned) / len(rs) * 100 if rs else None,
            'date_mismatch_n': sum(x['trade_date'] != x['pi_date'] for x in valid),
        }
    out['join_coverage'] = join_coverage

    planned_rows = [x for x in rows if x['chase_bps'] is not None]
    out['entry_all_matched'] = {
        **stats(planned_rows),
        'median_chase_bps': fmedian([x['chase_bps'] for x in planned_rows]),
        'mean_chase_bps': fmean([x['chase_bps'] for x in planned_rows]),
        'adverse_pct': sum(x['chase_bps'] > 0 for x in planned_rows) / len(planned_rows) * 100 if planned_rows else None,
        'entry_offset_cost': safe_sum([x['entry_cost'] for x in planned_rows]),
        'gross_at_plan': safe_sum([x['gross_at_plan'] for x in planned_rows]),
        'net_at_plan': (safe_sum([x['gross_at_plan'] for x in planned_rows]) or 0) - (safe_sum([x['fees'] for x in planned_rows]) or 0) if planned_rows else None,
    }
    chase_bins = [(-float('inf'), 0, '<=0'), (0, 50, '(0,50]'), (50, 150, '(50,150]'), (150, float('inf'), '>150')]
    out['entry_chase_bins'] = {}
    for lo, hi, label in chase_bins:
        rs = [x for x in planned_rows if (x['chase_bps'] <= 0 if label == '<=0' else (x['chase_bps'] > lo and x['chase_bps'] <= hi))]
        out['entry_chase_bins'][label] = {**stats(rs), 'median_chase_bps': fmedian([x['chase_bps'] for x in rs]), 'entry_offset_cost': safe_sum([x['entry_cost'] for x in rs])}
    out['entry_by_source'] = {}
    for s in ('DA', 'EXT', 'OTHER'):
        rs = [x for x in planned_rows if x['source'] == s]
        out['entry_by_source'][s] = {**stats(rs), 'median_chase_bps': fmedian([x['chase_bps'] for x in rs]), 'mean_chase_bps': fmean([x['chase_bps'] for x in rs]), 'adverse_pct': sum(x['chase_bps'] > 0 for x in rs)/len(rs)*100 if rs else None, 'entry_offset_cost': safe_sum([x['entry_cost'] for x in rs])}

    # Pearson correlation on matched rows; descriptive, not causal.
    corr_rows = [x for x in planned_rows if x['net_bps_row'] is not None]
    if len(corr_rows) >= 2:
        a = [x['chase_bps'] for x in corr_rows]
        b = [x['net_bps_row'] for x in corr_rows]
        ma, mb = statistics.mean(a), statistics.mean(b)
        den = math.sqrt(sum((v-ma)**2 for v in a) * sum((v-mb)**2 for v in b))
        out['entry_pearson_chase_vs_net_bps'] = sum((u-ma)*(v-mb) for u,v in zip(a,b))/den if den else None
    else:
        out['entry_pearson_chase_vs_net_bps'] = None

    money_rows = [x for x in rows if x['net'] is not None]
    positive_gross = sum(x['gross'] for x in money_rows if x['gross'] is not None and x['gross'] > 0)
    negative_gross = sum(x['gross'] for x in money_rows if x['gross'] is not None and x['gross'] < 0)
    total_fees = sum(x['fees'] for x in money_rows if x['fees'] is not None)
    out['fees'] = {
        'positive_gross_profit': positive_gross, 'negative_gross': negative_gross,
        'total_fees': total_fees, 'fee_over_positive_gross_pct': total_fees / positive_gross * 100 if positive_gross else None,
        'fee_source_counts': {}, 'fee_breakdown_samples': [],
    }
    for r in conn.execute(f"SELECT fees_source, COUNT(*) n FROM trade_records WHERE {base_where} GROUP BY fees_source", (start_date,)):
        out['fees']['fee_source_counts'][r[0] or '<NULL>'] = r[1]
    for x in rows:
        fb = x['metadata'].get('fee_breakdown')
        if fb and len(out['fees']['fee_breakdown_samples']) < 3:
            out['fees']['fee_breakdown_samples'].append(fb)

    notional_bins = [(0,1000,'<1000'),(1000,2000,'1000-1999'),(2000,5000,'2000-4999'),(5000,10000,'5000-9999'),(10000,float('inf'),'>=10000')]
    out['notional_bins'] = {}
    for lo,hi,label in notional_bins:
        rs = [x for x in rows if x['notional'] >= lo and x['notional'] < hi]
        st = stats(rs)
        st['roundtrip_min_commission_bps'] = (
            3.98 / (sum(x['notional'] for x in rs) / len(rs)) * 1e4
            if rs and sum(x['notional'] for x in rs) > 0 else None)
        out['notional_bins'][label] = st
    out['notional_threshold_impact'] = {}
    for threshold in (1000,2000,3000,5000,10000):
        rs = [x for x in rows if x['notional'] < threshold]
        out['notional_threshold_impact'][str(threshold)] = {'n':len(rs), 'pct':len(rs)/len(rows)*100 if rows else None, 'net':safe_sum([x['net'] for x in rs]), 'fees':safe_sum([x['fees'] for x in rs]), 'gross':safe_sum([x['gross'] for x in rs])}

    # Useful candidate cohorts and power, chosen only after the empirical buckets above.
    out['candidate_stats'] = {
        'DA_dead': stats([x for x in rows if x['source']=='DA' and x['mfe_pct'] is not None and x['mfe_pct']<.3]),
        'DA_alive': stats([x for x in rows if x['source']=='DA' and x['mfe_pct'] is not None and x['mfe_pct']>=.3]),
        'EXT_all': stats([x for x in rows if x['source']=='EXT']),
        'largest_exit': stats(lrs),
    }

    conn.close()
    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--db', type=Path, default=Path('data/ftseek_us.db'))
    parser.add_argument('--days', type=int, default=90)
    parser.add_argument('--out', type=Path, default=None)
    args = parser.parse_args()
    report = run(args.db, args.days)
    text = json.dumps(report, ensure_ascii=False, indent=2, default=str)
    if args.out:
        args.out.write_text(text, encoding='utf-8')
    print(text)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

#!/usr/bin/env python3
"""隔夜源头分桶与首个 EOD 平仓反事实（RFC-240 §11，只读）。

仅用与成交同基准的原始 1m K 的 15:52 价（复权日K禁用），含双腿最低佣金、无滑点（偏乐观）；
价格合理性校验不合格或缺价记 UNKNOWN。结论受 C14/C17 约束，不产生规则变更授权。
"""
import sys, json, math, sqlite3, statistics
from pathlib import Path
from datetime import datetime, time
from collections import defaultdict, Counter
from zoneinfo import ZoneInfo
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from app.execution.fee_model import estimate_round_trip
DB=ROOT/'data/ftseek_us.db'; DAILY_PATH=ROOT/'data/cache/daily_kline_v1.json'
REPLAY=ROOT/'data/replay_bars'; RAW_1M=ROOT/'data/replay_bars_1m'; RAW_DAILY=ROOT/'data/replay_bars_daily'
ET=ZoneInfo('America/New_York'); OUT=Path('/tmp/overnight_source_counterfactual_20270101.json')
PRICE_SANITY_MAX_PCT=20.0

def fnum(x):
    try: v=float(x)
    except (TypeError,ValueError): return None
    return v if math.isfinite(v) else None

def dtparse(x):
    try: d=datetime.fromisoformat(str(x).replace('Z','+00:00'))
    except (TypeError,ValueError): return None
    return d if d.tzinfo is not None else None

def jload(x):
    try: y=json.loads(x or '{}')
    except (TypeError,ValueError): return {}
    return y if isinstance(y,dict) else {}

def ssum(xs):
    a=[x for x in xs if x is not None]
    return sum(a) if a else None

def cluster(rows, value='net', notional='notional'):
    by=defaultdict(lambda:[0.0,0.0])
    for r in rows:
        v=r.get(value); n=r.get(notional); d=r.get('trade_date')
        if v is None or n is None or n<=0 or not d: continue
        by[d][0]+=v; by[d][1]+=n
    daily=[v/n*10000 for v,n in by.values() if n>0]
    out={'days':len(daily),'mean_bps':None,'t':None,'mde80_bps':None,'ci80_bps':None}
    if daily: out['mean_bps']=statistics.fmean(daily)
    if len(daily)>=2:
        sd=statistics.stdev(daily); se=sd/math.sqrt(len(daily))
        out.update(t=out['mean_bps']/se if se else None,mde80_bps=2.8016*se,
                   ci80_bps=[out['mean_bps']-1.2816*se,out['mean_bps']+1.2816*se])
    return out

def cluster_usd(rows,value='net'):
    by=defaultdict(float)
    for r in rows:
        if r.get(value) is not None and r.get('trade_date'): by[r['trade_date']]+=r[value]
    a=list(by.values()); out={'days':len(a),'mean_usd':None,'t':None,'mde80_usd':None}
    if a: out['mean_usd']=statistics.fmean(a)
    if len(a)>=2:
        se=statistics.stdev(a)/math.sqrt(len(a))
        out.update(t=out['mean_usd']/se if se else None,mde80_usd=2.8016*se)
    return out

def stats(rows):
    known=[r for r in rows if r.get('net') is not None]
    notional=sum(r['notional'] for r in known if r.get('notional') and r['notional']>0)
    net=ssum([r.get('net') for r in known]); cl=cluster(known)
    return {'n':len(rows),'known_net_n':len(known),'net_usd':net,'notional':notional,
            'net_bps':net/notional*10000 if net is not None and notional else None,
            'daily_t':cl['t'],'mde80_bps':cl['mde80_bps'],'days':cl['days'],
            'daily_mean_bps':cl['mean_bps'],'ci80_bps':cl['ci80_bps'],
            'underpowered_n_lt_30':len(rows)<30}

def delta_stats(rows):
    a=[r for r in rows if r.get('delta') is not None]
    orig=ssum([r['net'] for r in a]); cf=ssum([r['cf_net'] for r in a]); delta=ssum([r['delta'] for r in a])
    notional=sum(r['notional'] for r in a if r.get('notional') and r['notional']>0)
    cl=cluster(a,'delta'); cu=cluster_usd(a,'delta')
    winners=[r for r in a if r['net']>0]
    return {'n':len(a),'actual_net_usd':orig,'cf_net_usd':cf,'delta_usd':delta,
            'delta_bps':delta/notional*10000 if delta is not None and notional else None,
            'daily_t_bps':cl['t'],'mde80_bps':cl['mde80_bps'],'daily_mean_delta_bps':cl['mean_bps'],
            'daily_t_usd':cu['t'],'mde80_usd':cu['mde80_usd'],'days':cl['days'],
            'eod_better_n':sum(r['delta']>0 for r in a),'eod_worse_n':sum(r['delta']<0 for r in a),
            'original_winners_closed_n':len(winners),
            'original_winner_miskill_rate_pct':len(winners)/len(a)*100 if a else None,
            'original_winner_net_usd':ssum([r['net'] for r in winners]),
            'winner_foregone_net_usd':ssum([r['net']-r['cf_net'] for r in winners]),
            'winner_cf_still_positive_n':sum(r['cf_net']>0 for r in winners),
            'winner_cf_negative_n':sum(r['cf_net']<0 for r in winners),
            'underpowered_n_lt_30':len(a)<30}

def bucket(rows,keyfunc,kind='actual'):
    g=defaultdict(list)
    for r in rows: g[str(keyfunc(r) or 'UNKNOWN')].append(r)
    fn=delta_stats if kind=='delta' else stats
    return {k:fn(v) for k,v in sorted(g.items())}

def load_daily(symbols):
    """Raw (unadjusted) daily bars only; adjusted daily_kline_v1 is never used for USD PnL/gap."""
    out={}
    for s in symbols|{'US.SPY'}:
        p=RAW_DAILY/f"{s.replace('.','_')}.json"
        try: payload=json.loads(p.read_text())
        except (OSError,ValueError,TypeError): out[s]=[]; continue
        bars=payload.get('bars') if isinstance(payload,dict) else payload
        z=[]
        for b in bars or []:
            try:
                if isinstance(b,dict): d=str(b.get('time') or '')[:10]; q=dict(b)
                else: d=str(b[0])[:10]; q={'time':b[0],'open':b[1],'high':b[2],'low':b[3],'close':b[4]}
                datetime.strptime(d,'%Y-%m-%d');q['_date']=d;z.append(q)
            except (ValueError,TypeError,IndexError,KeyError):continue
        out[s]=sorted(z,key=lambda x:x['_date'])
    return out

def daily_bar(daily,s,d):
    return next((b for b in daily.get(s,[]) if b['_date']==d),None)

def prev_bar(daily,s,d):
    a=[b for b in daily.get(s,[]) if b['_date']<d]
    return a[-1] if a else None

def next_session(cal,d):
    return next((x for x in cal if x>d),None)

def _minute_eod_from_payload(payload,day):
    bars=payload.get('bars') if isinstance(payload,dict) else payload
    if not isinstance(bars,list): return None,None
    by={}
    for b in bars:
        try:
            if isinstance(b,dict): ts=b.get('time'); close=b.get('close')
            else: ts=b[0]; close=b[4]
            dt=datetime.fromisoformat(str(ts).replace('Z','+00:00'))
            local=dt.replace(tzinfo=ET) if dt.tzinfo is None else dt.astimezone(ET)
            px=fnum(close)
            if local.date().isoformat()==day and px and px>0: by[local.strftime('%H:%M')]=px
        except (TypeError,ValueError,IndexError,KeyError): continue
    for hm in ('15:52','15:51','15:53'):
        if hm in by: return by[hm],hm
    return None,None

def replay_eod(symbol,day):
    """Raw minute bars only, same price basis as fills; never backfill adjusted daily close."""
    p=REPLAY/f"{symbol.replace('.','_')}_{day}.json"
    try: payload=json.loads(p.read_text())
    except (OSError,ValueError,TypeError): payload=None
    px,hm=_minute_eod_from_payload(payload,day) if payload is not None else (None,None)
    if px:return px,f'replay_bars.{hm}.close'
    p=RAW_1M/f"{symbol.replace('.','_')}.json"
    try: payload=json.loads(p.read_text())
    except (OSError,ValueError,TypeError):return None,None
    px,hm=_minute_eod_from_payload(payload,day)
    return (px,f'replay_bars_1m.{hm}.close') if px else (None,None)

def add_cf(r,px,date,prefix):
    if px is None or px<=0 or r['entry_price'] is None or r['quantity'] is None: return
    sign=1 if r['direction']=='LONG' else -1
    gross=sign*(px-r['entry_price'])*r['quantity']
    fee=estimate_round_trip(r['quantity'],r['entry_price'],px,r['direction'],r['trade_date'],date)
    net=gross-fee['total']
    r[prefix+'gross']=gross; r[prefix+'fees']=fee['total']; r[prefix+'net']=net
    if prefix=='cf_':
        r['cf_net']=net; r['delta']=net-r['net'] if r.get('net') is not None else None
        r['cf_fee_detail']=fee

def corr(xs,ys,rank=False):
    a=[(x,y) for x,y in zip(xs,ys) if x is not None and y is not None]
    if len(a)<3:return {'n':len(a),'rho':None,'r':None}
    x=[q[0] for q in a]; y=[q[1] for q in a]
    def ranks(v):
        order=sorted(range(len(v)),key=lambda i:v[i]); out=[0.0]*len(v); i=0
        while i<len(v):
            j=i
            while j+1<len(v) and v[order[j+1]]==v[order[i]]:j+=1
            rank=(i+j)/2+1
            for k in range(i,j+1):out[order[k]]=rank
            i=j+1
        return out
    def pear(u,v):
        mu=statistics.fmean(u);mv=statistics.fmean(v)
        den=math.sqrt(sum((z-mu)**2 for z in u)*sum((z-mv)**2 for z in v))
        return sum((a-mu)*(b-mv) for a,b in zip(u,v))/den if den else None
    return {'n':len(a),'rho':pear(ranks(x),ranks(y)),'r':pear(x,y)}

conn=sqlite3.connect(DB.resolve().as_uri()+'?mode=ro',uri=True);conn.row_factory=sqlite3.Row;conn.execute('PRAGMA query_only=ON')
max_date=conn.execute('select max(trade_date) from trade_records').fetchone()[0]
start=conn.execute('select date(?,?)',(max_date,'-120 days')).fetchone()[0]
base="""t.source_type='PLAYBOOK_SIM' AND t.trade_date>=? AND t.exit_price>0 AND t.exit_time IS NOT NULL
AND COALESCE(json_extract(t.metadata_json,'$.exclusion_reason'),'')=''"""
sql=f"""SELECT t.id,t.trade_date,t.symbol,t.direction,t.entry_time,t.exit_time,t.entry_price,t.exit_price,
t.quantity,t.realized_pnl,t.pnl_net,t.fees_est,t.exit_reason,t.decision_id,t.metadata_json,
pi.id pi_id,pi.date pi_date,pi.symbol pi_symbol,pi.direction pi_direction,pi.horizon pi_horizon,
pi.raw_instruction_json,pi.created_at pi_created_at,pi.position_size pi_position_size,pi.entry_price pi_entry_price
FROM trade_records t LEFT JOIN playbook_instructions pi
ON pi.id=CAST(json_extract(t.metadata_json,'$.playbook_instruction_id') AS INTEGER)
WHERE {base} ORDER BY t.trade_date,t.id"""
allrows=[]
for rr in conn.execute(sql,(start,)):
    r=dict(rr);r['metadata']=jload(r.pop('metadata_json'));r['raw']=jload(r.get('raw_instruction_json'))
    r['decision_id']=r.get('decision_id') or r['metadata'].get('decision_id') or ''
    r['source']='DA' if r['decision_id'].startswith('DA-') else ('EXT' if r['decision_id'].startswith('EXT') else 'OTHER')
    r['entry_price']=fnum(r['entry_price']);r['quantity']=fnum(r['quantity']);r['net']=fnum(r['pnl_net'])
    r['notional']=r['entry_price']*r['quantity'] if r['entry_price'] and r['quantity'] else None
    expected='BUY' if r['direction']=='LONG' else 'SELL_SHORT'
    r['identity_ok']=bool(r.get('pi_id') is not None and r['symbol']==r.get('pi_symbol') and r['pi_direction']==expected and r['trade_date']==r.get('pi_date'))
    allrows.append(r)
rows=[]
for r in allrows:
    en=dtparse(r['entry_time']);ex=dtparse(r['exit_time'])
    if not en or not ex or ex<=en:continue
    r['_entry']=en;r['_exit']=ex;r['entry_date_et']=en.astimezone(ET).date().isoformat();r['exit_date_et']=ex.astimezone(ET).date().isoformat()
    if r['entry_date_et']!=r['exit_date_et']:rows.append(r)
symbols={r['symbol'] for r in allrows};daily=load_daily(symbols)
cal=[b['_date'] for b in daily.get('US.SPY',[]) if start<=b['_date']<=max_date]
if not cal:cal=sorted({b['_date'] for v in daily.values() for b in v if start<=b['_date']<=max_date})

# Load point-in-time premarket UE scan prices.
scanidx=defaultdict(list)
with (ROOT/'data/shadow/llm_universe_scan.jsonl').open() as fh:
    for line in fh:
        try:x=json.loads(line)
        except (ValueError,TypeError):continue
        if x.get('type')!='scan' or not (start<=str(x.get('date'))<=max_date):continue
        ts=dtparse(x.get('scanned_at'))
        for s in x.get('surfaced') or []:
            sym='US.'+str(s.get('symbol') or '').removeprefix('US.')
            px=fnum(s.get('scan_price'))
            if px and px>0:scanidx[(x.get('date'),sym)].append({'ts':ts,'price':px,'scanned_at':x.get('scanned_at')})

pm_cache={}
def pm_candidates(day):
    if day in pm_cache:return pm_cache[day]
    p=ROOT/f'data/premarket_rank_candidates_{day}.json';out={}
    try:x=json.loads(p.read_text())
    except (OSError,ValueError,TypeError):pm_cache[day]=out;return out
    for side in ('gainers','losers'):
        for kind in ('candidates','extreme'):
            for z in (x.get(side) or {}).get(kind) or []:
                sym='US.'+str(z.get('symbol') or '').removeprefix('US.')
                if fnum(z.get('price')):out[sym]={'price':fnum(z.get('price')),'gap_pct':fnum(z.get('change_pct')),'source':f'premarket_rank_candidates.{side}.{kind}','collected_at':x.get('collected_at')}
    pm_cache[day]=out;return out

def attach_premarket(r):
    if not r.get('identity_ok'):return
    raw=r['raw'];day=r['trade_date'];sym=r['symbol'];hit=None
    ue_ts=dtparse(raw.get('ue_scanned_at'))
    cand=scanidx.get((day,sym),[])
    if cand:
        eligible=[z for z in cand if ue_ts and z['ts'] and abs((z['ts']-ue_ts).total_seconds())<2]
        if not eligible:
            created=dtparse(r.get('pi_created_at'));eligible=[z for z in cand if z['ts'] and created and z['ts']<=created]
        if eligible:hit=max(eligible,key=lambda z:z['ts'])
    if hit:
        r['pm_price']=hit['price'];r['pm_source']='llm_universe_scan.scan_price';r['pm_scanned_at']=hit['scanned_at']
        pb=prev_bar(daily,sym,day);pc=fnum(pb.get('close')) if pb else None
        if pc and pc>0:r['pm_gap_pct']=(hit['price']/pc-1)*100;r['pm_prev_close']=pc
    else:
        z=pm_candidates(day).get(sym)
        if z:r.update(pm_price=z['price'],pm_gap_pct=z.get('gap_pct'),pm_source=z['source'],pm_scanned_at=z.get('collected_at'))
    r['planned_entry']=fnum(raw.get('planned_entry')) or fnum(r.get('pi_entry_price'))
    adm=raw.get('admission') or {};pre=adm.get('precheck') or {}
    r['planned_notional']=fnum((pre.get('metrics') or {}).get('notional')) or fnum((adm.get('metrics') or {}).get('notional'))

for r in allrows:
    attach_premarket(r)
    r['source_direction']=r['source']+'_'+r['direction'];r['month']=r['trade_date'][:7]
    rh=r['raw'].get('horizon')
    if rh:r['horizon']=str(rh);r['horizon_source']='raw_instruction_json'
    elif r.get('pi_horizon'):r['horizon']=str(r['pi_horizon']);r['horizon_source']='playbook_instructions.horizon_fallback'
    else:r['horizon']='UNKNOWN';r['horizon_source']='missing'
    if r.get('pm_gap_pct') is not None:
        sign=1 if r['direction']=='LONG' else -1;r['pm_aligned_gap_pct']=sign*r['pm_gap_pct'];g=abs(r['pm_gap_pct'])
        r['pm_abs_gap_bucket']='≤1%' if g<=1 else ('1–3%' if g<=3 else ('3–5%' if g<=5 else '>5%'))
    else:r['pm_aligned_gap_pct']=None;r['pm_abs_gap_bucket']='UNKNOWN'
    p=r.get('pm_price');r['pm_price_bucket']='UNKNOWN' if not p else ('<20' if p<20 else ('20–50' if p<50 else ('50–200' if p<200 else '≥200')))
    n=r.get('notional');r['notional_bucket']='UNKNOWN' if not n else ('<3000' if n<3000 else ('3000–5000' if n<5000 else ('5000–7000' if n<7000 else '≥7000')))
for r in rows:
    en=r['_entry'].astimezone(ET);day=r['entry_date_et']
    sessions=[x for x in cal if r['entry_date_et']<x<=r['exit_date_et']]
    r['trading_nights']=len(sessions) if sessions else None
    r['calendar_nights']=(datetime.strptime(r['exit_date_et'],'%Y-%m-%d')-datetime.strptime(r['entry_date_et'],'%Y-%m-%d')).days
    r['nights_bucket']='1夜' if r['trading_nights']==1 else ('2夜' if r['trading_nights']==2 else ('≥3夜' if r['trading_nights'] is not None and r['trading_nights']>=3 else 'UNKNOWN'))
    if en.time()>time(15,52):day=next_session(cal,day)
    r['decision_date_et']=day
    if not day:r['eod_unknown_reason']='next_session_unknown';continue
    decision=datetime.combine(datetime.strptime(day,'%Y-%m-%d').date(),time(15,52),tzinfo=ET)
    r['decision_ts_et']=decision.isoformat()
    if decision>=r['_exit']:r['eod_unknown_reason']='decision_not_before_exit';continue
    p52,src52=replay_eod(r['symbol'],day);bar=daily_bar(daily,r['symbol'],day);close=fnum(bar.get('close')) if bar else None
    r['p152_price']=p52;r['p152_source']=src52;r['raw_daily_close_diagnostic_only']=close
    if p52 and r['entry_price'] and r['entry_price']>0:
        deviation=abs(p52/r['entry_price']-1)*100;r['eod_entry_abs_deviation_pct']=deviation
        if deviation>PRICE_SANITY_MAX_PCT or r['direction'] not in ('LONG','SHORT'):
            r['eod_unknown_reason']=f'price_sanity_deviation_gt_{PRICE_SANITY_MAX_PCT:g}pct_or_bad_direction'
            r['price_sanity_rejected_price']=p52;p52=None
    if p52:r['eod_price']=p52;r['eod_price_source']=src52
    else:
        r['eod_unknown_reason']=r.get('eod_unknown_reason') or 'raw_minute_15_52_price_missing_or_rejected'
        continue
    add_cf(r,r['eod_price'],day,'cf_')
    r['first_eod_underwater']='水下' if r['cf_net']<0 else '非水下'

# DA instruction funnel and per-symbol outcomes.
inst=[]
for rr in conn.execute("SELECT * FROM playbook_instructions WHERE date>=? AND decision_id LIKE 'DA-%' ORDER BY date,id",(start,)):
    z=dict(rr);z['raw']=jload(z.get('raw_instruction_json'));inst.append(z)
inst_n=Counter(z['symbol'] for z in inst);executed_inst_n=Counter(z['symbol'] for z in inst if z.get('executed'))
da=[r for r in allrows if r['source']=='DA'];da_on=[r for r in rows if r['source']=='DA']
by_sym={}
for sym in sorted(set(inst_n)|{r['symbol'] for r in da}):
    a=[r for r in da if r['symbol']==sym];o=[r for r in da_on if r['symbol']==sym]
    monthly={m:sum(r['net'] for r in a if r['trade_date'].startswith(m) and r['net'] is not None) for m in sorted({r['trade_date'][:7] for r in a})}
    by_sym[sym]={'instructions':inst_n[sym],'executed_instruction_rows':executed_inst_n[sym],
                 'closed_clean_fills':len(a),'fill_days':len({r['trade_date'] for r in a}),
                 'net_usd':ssum([r['net'] for r in a]),'net_bps':stats(a)['net_bps'],
                 'overnight_n':len(o),'overnight_net_usd':ssum([r['net'] for r in o]),'monthly_net_usd':monthly,
                 'repeat_loser':len(a)>=3 and len({r['trade_date'] for r in a})>=2 and (ssum([r['net'] for r in a]) or 0)<0,
                 'persistent_loser_2mo_no_positive':sum(v<0 for v in monthly.values())>=2 and all(v<=0 for v in monthly.values())}
repeat_syms={s for s,z in by_sym.items() if z['repeat_loser']}
persistent_syms={s for s,z in by_sym.items() if z['persistent_loser_2mo_no_positive']}

def feature_block(rr):
    out={'coverage':{'n':len(rr),'pm_gap_n':sum(r.get('pm_gap_pct') is not None for r in rr),'pm_price_n':sum(r.get('pm_price') is not None for r in rr),'planned_notional_n':sum(r.get('planned_notional') is not None for r in rr)},
         'correlation_with_net_bps':{}}
    nb=[r['net']/r['notional']*10000 if r.get('net') is not None and r.get('notional') else None for r in rr]
    for k in ('pm_gap_pct','pm_aligned_gap_pct','pm_price','notional','planned_notional'):
        out['correlation_with_net_bps'][k]=corr([r.get(k) for r in rr],nb)
    for k in ('pm_abs_gap_bucket','pm_price_bucket','notional_bucket'):
        out[k]=bucket(rr,lambda r,k=k:r.get(k))
    return out

# Keep details serializable and auditable.
private=('metadata','raw','_entry','_exit','cf_fee_detail')
def public(r):return {k:v for k,v in r.items() if k not in private}
worst=sorted({r['symbol'] for r in rows},key=lambda s:sum(r['net'] or 0 for r in rows if r['symbol']==s))[:8]
actual_buckets={
 'source':bucket(rows,lambda r:r['source']),'direction':bucket(rows,lambda r:r['direction']),
 'source_direction':bucket(rows,lambda r:r['source']+'_'+r['direction']),
 'worst8_symbols':{s:stats([r for r in rows if r['symbol']==s]) for s in worst},
 'trading_nights':bucket(rows,lambda r:r.get('nights_bucket','UNKNOWN')),
 'first_eod_underwater':bucket(rows,lambda r:r.get('first_eod_underwater','UNKNOWN')),
 'horizon':bucket(rows,lambda r:r.get('horizon','UNKNOWN'))}
delta_groups={'overall':delta_stats(rows),'source':bucket(rows,lambda r:r['source'],'delta'),
 'direction':bucket(rows,lambda r:r['direction'],'delta'),'source_direction':bucket(rows,lambda r:r.get('source_direction',r['source']+'_'+r['direction']),'delta'),
 'trading_nights':bucket(rows,lambda r:r.get('nights_bucket','UNKNOWN'),'delta'),'first_eod_underwater':bucket(rows,lambda r:r.get('first_eod_underwater','UNKNOWN'),'delta'),
 'horizon':bucket(rows,lambda r:r.get('horizon','UNKNOWN'),'delta'),'symbol':bucket(rows,lambda r:r['symbol'],'delta'),
 'month':bucket(rows,lambda r:r['trade_date'][:7],'delta'),'pm_abs_gap_bucket':bucket(rows,lambda r:r.get('pm_abs_gap_bucket','UNKNOWN'),'delta'),
 'pm_price_bucket':bucket(rows,lambda r:r.get('pm_price_bucket','UNKNOWN'),'delta'),'notional_bucket':bucket(rows,lambda r:r.get('notional_bucket','UNKNOWN'),'delta')}
# Same-basis 15:52 subset is the primary arm; no adjusted-daily-close economic arm.
p52_arm=[r for r in rows if r.get('p152_price') is not None and r.get('delta') is not None]
positive_n30=[]
for dim,groups in delta_groups.items():
    if dim in ('overall','month','symbol'):continue
    for k,v in groups.items():
        if k!='UNKNOWN' and v['n']>=30 and (v['delta_usd'] or 0)>0:
            selector={'source_direction':lambda r:r.get('source_direction'),
                      'direction':lambda r:r.get('direction'),
                      'source':lambda r:r.get('source'),
                      'trading_nights':lambda r:r.get('nights_bucket'),
                      'first_eod_underwater':lambda r:r.get('first_eod_underwater'),
                      'horizon':lambda r:r.get('horizon'),
                      'pm_abs_gap_bucket':lambda r:r.get('pm_abs_gap_bucket'),
                      'pm_price_bucket':lambda r:r.get('pm_price_bucket'),
                      'notional_bucket':lambda r:r.get('notional_bucket')}[dim]
            subset=[r for r in rows if selector(r)==k]
            positive_n30.append({'dimension':dim,'bucket':k,**v,
                                 'monthly_delta':bucket(subset,lambda r:r['trade_date'][:7],'delta')})

report={'schema':'overnight_source_counterfactual.v1','generated_at':datetime.now(ET).isoformat(),
 'window':{'start':start,'end':max_date,'days':120},
 'population':{'overnight_n':len(rows),'et_days':len({r['trade_date'] for r in rows}),'overall':stats(rows),
               'source_counts':Counter(r['source'] for r in rows),'instruction_identity_ok_n':sum(r['identity_ok'] for r in rows)},
 'definitions':{'nights':'US trading sessions after entry ET date through exit ET date; weekend/holiday calendar nights separately retained',
                'underwater':'modeled net PnL at first usable EOD decision <0, including fee_model two legs',
                'price':'raw replay_bars 15:52 close, then 15:51/15:53; replay_bars_1m fallback; adjusted daily close never used; missing/rejected=UNKNOWN',
                'price_sanity':f'EOD/entry absolute deviation >{PRICE_SANITY_MAX_PCT:g}% or invalid direction => UNKNOWN; diagnostic guard, not a trading threshold',
                'fees':'app.execution.fee_model.estimate_round_trip, two legs and minimum commission; no slippage, so counterfactual is optimistic',
                'net_bps':'sum USD net / sum entry notional * 10000','mde80':'2.8016 * standard error of daily clustered bps',
                'miskill':'original pnl_net>0 positions that would be closed at first EOD; foregone=sum(actual-cf) over those winners',
                'premarket_gap':'UE scan_price / previous raw replay_bars_daily close -1; fallback premarket_rank_candidates change_pct; no adjusted daily price and no text extraction',
                'horizon':'raw_instruction_json.horizon first, playbook_instructions.horizon fallback with provenance',
                'da_funnel':'instructions=all DA-% playbook_instructions rows including SKIP; fills=closed clean PLAYBOOK_SIM trades; persistent=at least two losing months and no positive month'},
 'actual_buckets':actual_buckets,'counterfactual':{'primary_hybrid':delta_groups,
      'price_coverage':Counter(r.get('eod_price_source') or 'UNKNOWN' for r in rows),
      'unknown_n':sum(r.get('delta') is None for r in rows),
      'unknown_reason_counts':Counter(r.get('eod_unknown_reason') or 'NONE' for r in rows),
      'price_sanity_rejected_n':sum(r.get('price_sanity_rejected_price') is not None for r in rows),
      'pure_15_52_subset':delta_stats(p52_arm),
      'adjusted_daily_close_used_for_economics':False,
      'positive_n30_exploratory':positive_n30},
 'da_source':{'instruction_n':len(inst),'symbols':dict(sorted(by_sym.items(),key=lambda kv:kv[1]['net_usd'] if kv[1]['net_usd'] is not None else 0)),
              'repeat_loser_symbols':sorted(repeat_syms),'persistent_loser_symbols':sorted(persistent_syms),
              'all_da_features':feature_block(da),'repeat_loser_features':feature_block([r for r in da if r['symbol'] in repeat_syms]),
              'persistent_loser_features':feature_block([r for r in da if r['symbol'] in persistent_syms]),
              'overnight_features':feature_block(da_on)},
 'trades':[public(r) for r in rows],
 'limitations':['No slippage or queue model: EOD counterfactual is optimistic.',
                'C14/C17 prohibit mechanical EOD reduction/flattening; this is measurement only.',
                'All subset results are descriptive/exploratory; n<30 is explicitly underpowered.']}
OUT.write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False,default=str)+'\n')
summary={'out':str(OUT),'population':report['population'],'price_coverage':report['counterfactual']['price_coverage'],
         'cf':delta_groups['overall'],'unknown_reason_counts':report['counterfactual']['unknown_reason_counts'],
         'positive_n30':positive_n30,'repeat_losers':sorted(repeat_syms),'persistent_losers':sorted(persistent_syms)}
Path('/tmp/overnight_source_counterfactual_20270101_summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2,default=str)+'\n')
print(json.dumps(summary,ensure_ascii=False,indent=2,default=str))
conn.close()

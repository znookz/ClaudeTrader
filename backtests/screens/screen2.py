"""One-off cost/feasibility screen (not a backtest, not a trial). Run from the repo root. See llm-docs/lessons.md."""
import sys
import json, numpy as np, pandas as pd
ev=json.load(open('data/events/events.json',encoding='utf-8'))
now=pd.Timestamp('2026-12-21',tz='UTC')
times=sorted(pd.Timestamp(x['time_utc']) for x in ev if x['impact']=='high' and pd.Timestamp(x['time_utc'])<now)
names={pd.Timestamp(x['time_utc']):x['name'] for x in ev}
def run(tf, settle_min, hold_h, label):
    d=pd.read_parquet(f'data/XAUUSDm/{tf}.parquet').set_index('time')
    step=pd.Timedelta(minutes={'H1':60,'M15':15}[tf])
    rows=[]
    for t in times:
        if t<d.index[0]+pd.Timedelta(days=2): continue
        end=d.index+step                                  # bar close times
        i=np.searchsorted(end.values,(t+pd.Timedelta(minutes=settle_min)).to_datetime64())   # first bar ending >= event+settle
        if i>=len(d)-hold_h*(60//(step.seconds//60))-1 or i<2: continue
        entry=d.close.iloc[i]
        # initial move: from close of the bar BEFORE the bar containing the event to entry
        j=np.searchsorted(end.values,t.to_datetime64(),side='right')-1   # last bar closed before event
        if j<0: continue
        init=entry-d.close.iloc[j]
        k=i+hold_h*(60//(step.seconds//60))
        fwd=d.close.iloc[k]-entry
        sp=d.spread.iloc[i]*0.001
        rows.append((t,names.get(t),init,fwd,sp))
    r=pd.DataFrame(rows,columns=['t','name','init','fwd','sp'])
    r=r[r.init.abs()>0]
    pnl=np.sign(r.init)*r.fwd
    print(f'{label}: n={len(r)} mean gross {pnl.mean():.2f} USD (se {pnl.std()/np.sqrt(len(r)):.2f}), median {pnl.median():.2f}, mean spread {r.sp.mean():.2f}, mean |init| {r.init.abs().mean():.2f}, hit {np.mean(pnl>0):.2f}')
    return r
for h in (1,2,4):
    run('H1',30,h,f'H1 10y  settle30m hold{h}h')
for h in (1,2,4):
    run('M15',30,h,f'M15 2y  settle30m hold{h}h')

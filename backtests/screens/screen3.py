"""One-off cost/feasibility screen (not a backtest, not a trial). Run from the repo root. See llm-docs/lessons.md."""
import sys, numpy as np, pandas as pd
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from datetime import date
from tools.news.config import load_events_config
from tools.news import fred
cfg=load_events_config()
obs={}
for sid in ('DFII10','DTWEXBGS'):
    o=fred.series_observations(cfg,sid,date(2016,6,1)); obs[sid]=pd.Series({pd.Timestamp(d,tz='UTC'):v for d,v in o})
    print(sid,len(o),o[0][0],o[-1][0])
g=pd.read_parquet('data/XAUUSDm/D1.parquet').set_index('time').close
m=pd.DataFrame({'g':g}); 
for k,s in obs.items(): m[k]=s.reindex(m.index,method='ffill')   # value known at/before that day (FRED publishes next day; lag below)
m=m.dropna()
# lag macro one extra day (publication delay) -> no look-ahead
for k in obs: m[k]=m[k].shift(1)
for k in obs:
    for L,Hh in ((20,20),(20,5),(60,20)):
        ch=m[k]-m[k].shift(L) if k=='DFII10' else (m[k]/m[k].shift(L)-1)*100
        fwd=m.g.shift(-Hh)-m.g
        d=pd.DataFrame({'ch':ch,'fwd':fwd,'p':m.g}).dropna()
        d['sig']=-np.sign(d.ch)            # yields/USD down -> long gold
        pnl=d.sig*d.fwd
        # non-overlapping sampling every Hh days
        s=pnl.iloc[::Hh]
        print(f'{k} lookback{L}d hold{Hh}d: n={len(s)} mean gross {s.mean():.1f} USD se {s.std()/np.sqrt(len(s)):.1f} t={s.mean()/(s.std()/np.sqrt(len(s))):.2f} hit {np.mean(s>0):.2f} | corr(ch,fwd)={d.ch.corr(d.fwd):.3f}')
print('gold avg price move over 20d (abs):',round(float((m.g.shift(-20)-m.g).abs().mean()),1),'USD; round-trip cost ~0.4 USD')

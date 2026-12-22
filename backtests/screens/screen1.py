"""One-off cost/feasibility screen (not a backtest, not a trial). Run from the repo root. See llm-docs/lessons.md."""
import sys, numpy as np, pandas as pd, json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
g=pd.read_parquet('data/XAUUSDm/H1.parquet').set_index('time'); e=pd.read_parquet('data/EURUSDm/H1.parquet').set_index('time')
df=pd.DataFrame({'g':g.close,'e':e.close,'gs':g.spread*0.001}).dropna()   # gold spread in USD (point 0.001 per symbol_info.json)
df['rg']=np.log(df.g).diff(); df['re']=np.log(df.e).diff()
# only consecutive hourly bars (skip gaps > 1.5h)
gap=df.index.to_series().diff()>pd.Timedelta(hours=1.5)
W=500
cov=df.rg.rolling(W).cov(df.re); var=df.re.rolling(W).var()
beta=(cov/var).shift(1)                         # lagged: only past data
resid=df.rg-beta*df.re
sd=resid.rolling(W).std().shift(1)
z=resid/sd
df['z']=z
res={}
for H in (1,2,4):
    fwd=df.g.shift(-H)-df.g                     # entry at close of signal bar, exit H bars later (USD)
    ok=(~gap)&(~gap.shift(-H,fill_value=False))
    sig=(z.abs()>=2)&ok&fwd.notna()
    # fade the residual: if z>0 (gold rose too much) -> short
    pnl=-np.sign(z[sig])*fwd[sig]
    n=int(sig.sum()); yrs=(df.index[-1]-df.index[0]).days/365.25
    res[H]=dict(n=n,per_day=round(n/(yrs*252),2),mean_gross_usd=round(float(pnl.mean()),3),se=round(float(pnl.std()/np.sqrt(n)),3),
                med_spread=round(float(df.gs[sig].median()),2),mean_spread=round(float(df.gs[sig].mean()),2))
print(json.dumps(res,indent=1))
# cost: round-trip = spread paid once (bid/ask) ~ spread; slippage extra. Print net vs spread
for H,v in res.items(): print(H,'net of mean spread',round(v['mean_gross_usd']-v['mean_spread'],3))
# by half of the sample for stability (descriptive)
h=len(df)//2
for name,sl in (('first half',slice(0,h)),('second half',slice(h,None))):
    d=df.iloc[sl]; zz=d.z; fwd=(d.g.shift(-2)-d.g); s=(zz.abs()>=2)&fwd.notna()
    p=-np.sign(zz[s])*fwd[s]; print(name,'H=2 n',int(s.sum()),'mean gross',round(float(p.mean()),3))

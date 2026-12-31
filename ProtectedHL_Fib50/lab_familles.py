"""Familles à positions longues (momentum journalier, MA, fenêtres horaires, RSI, Donchian H4) sur XAUUSD H1.
PnL en bps, coût 1,1 bp par côté. Classement 2012-2019, lecture 2020 → fév. 2023.
    python lab_familles.py _cache/xau_m1.npz [split 2020-01-01] [coût bp 1.1] [sortie.csv]
"""
import numpy as np, pandas as pd, itertools
import sys
NPZ=sys.argv[1] if len(sys.argv)>1 else '_cache/xau_m1.npz'
SPLIT_ARG=sys.argv[2] if len(sys.argv)>2 else '2020-01-01'
COST_ARG=float(sys.argv[3]) if len(sys.argv)>3 else 1.1
OUT=sys.argv[4] if len(sys.argv)>4 else 'lab_familles_results.csv'
_d=np.load(NPZ)
_m1=pd.DataFrame({'Open':_d['o'],'High':_d['h'],'Low':_d['l'],'Close':_d['c']},index=pd.to_datetime(_d['t'],utc=True))
h1=_m1.resample('1h').agg({'Open':'first','High':'max','Low':'min','Close':'last'}).dropna(); C=h1.Close
ret=np.log(C).diff().shift(-1).fillna(0)*1e4   # bps earned by position held from close t to close t+1
SPLIT=pd.Timestamp(SPLIT_ARG,tz='UTC')
COST=COST_ARG  # bps per unit of turnover (per side)
def pnl(pos,cost=COST):
    pos=pos.reindex(h1.index).fillna(0).clip(-1,1)
    return pos*ret - pos.diff().abs().fillna(abs(pos.iloc[0]))*cost
def stats(p):
    m=p.resample('ME').sum(); y=p.resample('YE').sum()
    m=m[m.index>=p.index[0]+pd.Timedelta(days=1)]
    sd=p.resample('D').sum(); sd=sd[sd!=0]
    sh=sd.mean()/sd.std()*np.sqrt(252) if sd.std()>0 else 0
    return dict(ann_bps=y.mean(), sharpe=sh, pm=(m>0).mean(), py=(y>0).mean(), worst_m=m.min(), n_y=len(y))
def evaluate(name,pos):
    p=pnl(pos); tr,te=p[p.index<SPLIT],p[p.index>=SPLIT]
    s1,s2=stats(tr),stats(te); p2=pnl(pos,2*COST); s3=stats(p2[p2.index<SPLIT]); s4=stats(p2[p2.index>=SPLIT])
    turn=pos.reindex(h1.index).fillna(0).diff().abs().sum()/ (len(h1)/24/260)
    return dict(name=name,**{f'tr_{k}':v for k,v in s1.items()},**{f'te_{k}':v for k,v in s2.items()},
                tr_sh_x2=s3['sharpe'],te_sh_x2=s4['sharpe'],turn_per_day=turn)
D=C.resample('1D').last().dropna()
def daily_to_h1(sig):  # signal known at daily close d -> held from next bar onward
    s=sig.copy(); s.index=s.index+pd.Timedelta(days=1)
    return s.reindex(h1.index,method='ffill')
rows=[]
# A TSMOM
for n in [5,10,20,40,60,100,150,200]:
    rows.append(evaluate(f'tsmom_{n}',daily_to_h1(np.sign(D-D.shift(n)))))
    rows.append(evaluate(f'tsmom_long_{n}',daily_to_h1((D>D.shift(n)).astype(float))))
# B MA cross / price vs MA
for f,s in [(5,20),(10,50),(20,100),(50,200),(1,20),(1,50),(1,100),(1,200)]:
    sig=np.sign(D.rolling(f).mean()-D.rolling(s).mean())
    rows.append(evaluate(f'ma_{f}_{s}',daily_to_h1(sig)))
# C hour windows (UTC hours of bar open), long/short
hr=pd.Series(h1.index.hour,index=h1.index)
trend20=daily_to_h1(np.sign(D-D.rolling(20).mean()))
for st in range(24):
    for L in [1,2,3,4,6,8,10,12]:
        hs=[(st+i)%24 for i in range(L)]
        inw=hr.isin(hs).astype(float)
        # position held for bar whose open hour in hs: pos at close of previous bar
        w=inw.shift(-1).fillna(0)
        for dr in [1,-1]:
            rows.append(evaluate(f'hour_{st}_{L}_{dr}',w*dr))
        rows.append(evaluate(f'hourtr_{st}_{L}',w*trend20))
# E RSI2 mean reversion with daily trend
def rsi(x,n):
    d=x.diff(); u=d.clip(lower=0).ewm(alpha=1/n).mean(); v=(-d.clip(upper=0)).ewm(alpha=1/n).mean(); return 100-100/(1+u/v)
for n in [2,3,5]:
    r=rsi(C,n)
    for th in [5,10,20]:
        for hold in [3,6,12,24]:
            lo=(r<th).astype(float); sh=(r>100-th).astype(float)
            raw=(lo-sh)
            pos=raw.replace(0,np.nan).ffill(limit=hold-1).fillna(0)
            rows.append(evaluate(f'rsi{n}_{th}_{hold}_tr',pos.where(np.sign(pos)==trend20,0)))
            rows.append(evaluate(f'rsi{n}_{th}_{hold}',pos))
# F Donchian on H4
H4=h1.resample('4h').agg({'High':'max','Low':'min','Close':'last'}).dropna()
for n in [20,55,100]:
    for x in [10,20,50]:
        if x>=n: continue
        up=H4.Close>H4.High.rolling(n).max().shift(1); dn=H4.Close<H4.Low.rolling(n).min().shift(1)
        exl=H4.Close<H4.Low.rolling(x).min().shift(1); exs=H4.Close>H4.High.rolling(x).max().shift(1)
        p=np.zeros(len(H4)); cur=0
        for i,(a,b,c,dd) in enumerate(zip(up.values,dn.values,exl.values,exs.values)):
            if cur==1 and c: cur=0
            if cur==-1 and dd: cur=0
            if a: cur=1
            elif b: cur=-1
            p[i]=cur
        s=pd.Series(p,index=H4.index+pd.Timedelta(hours=4)-pd.Timedelta(hours=1))
        rows.append(evaluate(f'donch4h_{n}_{x}',s.reindex(h1.index,method='ffill')))
R=pd.DataFrame(rows); R.to_csv(OUT,index=False)
pd.set_option('display.width',250); pd.set_option('display.max_columns',30)
print(len(R))
cols=['name','tr_ann_bps','tr_sharpe','tr_pm','tr_py','te_ann_bps','te_sharpe','te_pm','te_py','tr_sh_x2','te_sh_x2','turn_per_day']
print(R.sort_values('tr_sharpe',ascending=False)[cols].head(40).round(2).to_string())

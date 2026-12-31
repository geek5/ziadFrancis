"""ORB New York + confirmations, ES / NQ.
Range 09:30-09:45 ET ; 1re clôture M1 hors du range avant 11:30 = cassure (sens d).
- base     : entrée à la cassure.
- cont_X   : on attend, dans les 60 min après la cassure, un signal X dans le sens d → marché.
- rev_X    : cassure ratée : après la cassure, une clôture M1 revient dans le range, puis un signal X dans le
             sens −d (avant 12:00) → marché dans le sens opposé.  rev_inside = entrée dès la clôture dans le range.
X ∈ iFVG 1/2/5 min, MSS 2/5 min (inversion PH/PL du petit timeframe, pivots 3/3).
SL : « range » (autre borne pour la continuation, extrême depuis la cassure pour l'inversion) ou « sig » (SL du signal).
Sortie : TP en R ou 15:55 ET.  Classement 2020-2023, lecture 2024 → fin.
    python orb_confirm.py _cache   # → orb_confirm_results.csv
"""
import sys, itertools, numpy as np, pandas as pd
from concurrent.futures import ProcessPoolExecutor
import mtf_entries as mt
from data import make_bars
from protected_hl import run_indicator
U=(sys.argv[1] if len(sys.argv)>1 else '_cache').rstrip('/')+'/'
SPLIT=pd.Timestamp('2024-01-01',tz='UTC')
def load(mk):
    d=np.load(U+mk+'_m1.npz')
    return pd.DataFrame({'Open':d['o'],'High':d['h'],'Low':d['l'],'Close':d['c'],'Volume':d['v']},index=pd.to_datetime(d['t'],utc=True))
def ltf_signals(m1,tf,kind):
    bars,_=make_bars(m1,tf)
    if kind=='ifvg':
        out=[mt.signals_ifvg(bars,tf,np.full(len(bars),s)) for s in (1,-1)]
    else:
        _,ev=run_indicator(bars,3,3,500); ev=ev[ev.cause=='flip']
        t=bars.index[ev.event_bar.to_numpy()]+pd.Timedelta(tf)
        out=[pd.DataFrame({'time':t,'dir':np.where(ev.kind=='PL',1,-1),'sl':ev.price.to_numpy()})]
    s=pd.concat(out)[['time','dir','sl']].sort_values('time').reset_index(drop=True)
    return s
def days_info(m1):
    idx=m1.index; H,L,C=(m1[c].to_numpy(float) for c in('High','Low','Close'))
    days=pd.DatetimeIndex(idx.tz_convert('America/New_York').normalize().unique())
    rows=[]
    for d in days:
        if d.weekday()>=5: continue
        s=(d+pd.Timedelta(hours=9,minutes=30)).tz_convert('UTC')
        a,b=idx.searchsorted(s),idx.searchsorted(s+pd.Timedelta(minutes=15))
        e=idx.searchsorted(s+pd.Timedelta(hours=2)); e2=idx.searchsorted(s+pd.Timedelta(hours=2,minutes=30))
        if b-a<9 or e<=b: continue
        hi,lo=H[a:b].max(),L[a:b].min(); c=C[b:e]
        up,dn=np.flatnonzero(c>hi),np.flatnonzero(c<lo)
        ku=up[0] if len(up) else 10**9; kd=dn[0] if len(dn) else 10**9
        if ku==kd==10**9: continue
        k,dr=(ku,1) if ku<kd else (kd,-1); ib=b+k
        tb=idx[ib]+pd.Timedelta(minutes=1)
        cc=C[ib+1:e2]; back=np.flatnonzero((cc<hi)&(cc>lo)) if dr==1 else np.flatnonzero((cc>lo)&(cc<hi))
        ti=idx[ib+1+back[0]]+pd.Timedelta(minutes=1) if len(back) else pd.NaT
        rows.append(dict(day=d,hi=hi,lo=lo,dir=dr,tb=tb,ti=ti,ib=ib,end=(d+pd.Timedelta(hours=15,minutes=55)).tz_convert('UTC'),
                         noon=(d+pd.Timedelta(hours=12)).tz_convert('UTC')))
    return pd.DataFrame(rows)
def first_sig(S,t0,t1,d):
    st=S.time.to_numpy(); i=np.searchsorted(st,np.datetime64(t0.tz_convert(None)),'left')
    j=np.searchsorted(st,np.datetime64(t1.tz_convert(None)),'right')
    sub=S.iloc[i:j]; sub=sub[sub.dir==d]
    return None if sub.empty else sub.iloc[0]
def mk_row(t,d,sl,end): return (t,d,'market',np.nan,sl,t+pd.Timedelta(minutes=1),end)
def build(mk):
    m1=load(mk); D=days_info(m1)
    H=m1.High.to_numpy(); L=m1.Low.to_numpy()
    S={f'ifvg{tf}':ltf_signals(m1,f'{tf}min','ifvg') for tf in (1,2,5)}
    S.update({f'mss{tf}':ltf_signals(m1,f'{tf}min','mss') for tf in (2,5)})
    for k in S: S[k]['time']=pd.to_datetime(S[k].time,utc=True).dt.tz_convert(None)
    sigs={}
    sigs[('base','range')]=[mk_row(r.tb,r.dir,r.lo if r.dir==1 else r.hi,r.end) for r in D.itertuples()]
    for x,Sx in S.items():
        for slm in ('range','sig'):
            rows=[]
            for r in D.itertuples():
                s=first_sig(Sx,r.tb,r.tb+pd.Timedelta(minutes=60),r.dir)
                if s is None: continue
                t=pd.Timestamp(s.time,tz='UTC')
                rows.append(mk_row(t,r.dir,(r.lo if r.dir==1 else r.hi) if slm=='range' else s.sl,r.end))
            sigs[(f'cont_{x}',slm)]=rows
    for x in ['inside']+list(S):
        for slm in ('range','sig'):
            if x=='inside' and slm=='sig': continue
            rows=[]
            for r in D.itertuples():
                if pd.isna(r.ti) or r.ti>r.noon: continue
                if x=='inside': t,ssl=r.ti,None
                else:
                    s=first_sig(S[x],r.ti,r.noon,-r.dir)
                    if s is None: continue
                    t=pd.Timestamp(s.time,tz='UTC'); ssl=s.sl
                i1=m1.index.searchsorted(t)
                ext=H[r.ib:i1].max() if r.dir==1 else L[r.ib:i1].min()   # extrême de la fausse cassure
                rows.append(mk_row(t,-r.dir,ext if (slm=='range' or ssl is None) else ssl,r.end))
            sigs[(f'rev_{x}',slm)]=rows
    return m1,sigs
def stats(r,p):
    return {f'{p}_n':len(r),f'{p}_avgR':r.mean() if len(r) else np.nan,f'{p}_t':r.mean()/r.std()*np.sqrt(len(r)) if len(r)>2 else 0}
def job(mk):
    m1,sigs=build(mk); out=[]; keep={}
    for (name,slm),rows in sigs.items():
        sig=pd.DataFrame(rows,columns=['time','dir','mode','price','sl','expiry','exit_by'])
        for tp in (1.0,2.0,3.0,np.inf):
            tr=mt.simulate(m1,sig,tp,1.0,0.1)
            if not len(tr): continue
            s=pd.to_datetime(tr.signal_time,utc=True)
            for side,mask in (('both',np.ones(len(tr),bool)),('long',tr.dir.to_numpy()==1),('short',tr.dir.to_numpy()==-1)):
                t=tr[mask]; ss=s[mask]
                y=t.groupby(ss.dt.year).r_net.sum(); m=t.groupby(ss.dt.to_period('M')).r_net.sum()
                out.append(dict(mk=mk,setup=name,sl=slm,tp=tp,side=side,**stats(t.r_net[ss<SPLIT],'tr'),**stats(t.r_net[ss>=SPLIT],'te'),
                                years_pos=f'{(y>0).sum()}/{len(y)}',months_pos=(m>0).mean(),gross=t.r_gross.mean()))
            keep[(name,slm,tp)]=tr[['signal_time','dir','r_net']]
    pd.to_pickle(keep,f'orbconf_tr_{mk}.pkl')
    print(mk,'ok',flush=True)
    return out
if __name__=='__main__':
    with ProcessPoolExecutor(2) as ex: rows=sum(ex.map(job,['es_cfd','nq_cfd']),[])
    R=pd.DataFrame(rows); R.to_csv('orb_confirm_results.csv',index=False)
    pd.set_option('display.width',250)
    print(R[R.tr_n>=80].sort_values('tr_t',ascending=False).head(40).round(3).to_string())

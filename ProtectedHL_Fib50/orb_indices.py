"""ORB New York (09:30 ET, heure d'été gérée) sur ES / NQ (CFD Dukascopy M1), classement 2020-2023, lecture 2024 → oct. 2026.
    python orb_indices.py      # → orb_idx_results.csv
"""
import sys, itertools, numpy as np, pandas as pd
from concurrent.futures import ProcessPoolExecutor
import mtf_entries as mt
U='_cache/'   # npz créés depuis pine indicateurs/backtest/data/<MARCHÉ>/1m
SPLIT=pd.Timestamp('2024-01-01',tz='UTC')
def load(mk):
    d=np.load(U+mk+'_m1.npz')
    return pd.DataFrame({'Open':d['o'],'High':d['h'],'Low':d['l'],'Close':d['c']},index=pd.to_datetime(d['t'],utc=True))
def orb(m1,or_min,sl_mode,entry_h=2):
    idx=m1.index; H,L,C=(m1[c].to_numpy(float) for c in('High','Low','Close'))
    loc=idx.tz_convert('America/New_York'); days=pd.DatetimeIndex(loc.normalize().unique())
    rows=[]
    for d in days:
        if d.weekday()>=5: continue
        s=(d+pd.Timedelta(hours=9,minutes=30)).tz_convert('UTC'); end=(d+pd.Timedelta(hours=15,minutes=55)).tz_convert('UTC')
        a,b=idx.searchsorted(s),idx.searchsorted(s+pd.Timedelta(minutes=or_min)); e=idx.searchsorted(s+pd.Timedelta(hours=entry_h))
        if b-a<or_min*0.6 or e<=b: continue
        hi,lo=H[a:b].max(),L[a:b].min(); c=C[b:e]
        up,dn=np.flatnonzero(c>hi),np.flatnonzero(c<lo)
        ku=up[0] if len(up) else 10**9; kd=dn[0] if len(dn) else 10**9
        if ku==kd==10**9: continue
        k,dr=(ku,1) if ku<kd else (kd,-1)
        sl=(lo if dr==1 else hi) if sl_mode=='range' else (hi+lo)/2
        t=idx[b+k]+pd.Timedelta(minutes=1)
        rows.append((t,dr,'market',np.nan,sl,t+pd.Timedelta(minutes=1),end))
    return pd.DataFrame(rows,columns=['time','dir','mode','price','sl','expiry','exit_by'])
def dtrend(m1,times,n=20):
    dc=m1.Close.resample('1D').last().dropna(); tr=np.sign(dc-dc.rolling(n).mean())
    pos=dc.index.searchsorted(times.normalize(),side='left')-1   # veille
    return np.where(pos>=0,tr.to_numpy()[np.clip(pos,0,None)],0)
def st(r,p):
    return {f'{p}_n':len(r),f'{p}_avgR':r.mean(),f'{p}_t':r.mean()/r.std()*np.sqrt(len(r)) if len(r)>1 else 0}
def job(a):
    mk,om,slm=a; m1=load(mk); sig=orb(m1,om,slm); t=pd.DatetimeIndex(sig.time)
    out=[]; keep={}
    for fn,mask in {'none':np.ones(len(sig),bool),'daily':dtrend(m1,t)==sig.dir.to_numpy(),'long':sig.dir.to_numpy()==1}.items():
        for tp in [1.0,2.0,3.0,np.inf]:
            tr=mt.simulate(m1,sig[mask],tp,1.0,0.1); s=pd.to_datetime(tr.signal_time,utc=True)
            y=tr.groupby(s.dt.year).r_net.sum()
            out.append(dict(mk=mk,or_min=om,sl=slm,filt=fn,tp=tp,**st(tr.r_net[s<SPLIT],'tr'),**st(tr.r_net[s>=SPLIT],'te'),
                            years_pos=(y>0).mean(),gross=tr.r_gross.mean()))
            keep[(fn,tp)]=tr[['signal_time','r_net']]
    pd.to_pickle(keep,f'orbtr_{mk}_{om}_{slm}.pkl')
    return out
if __name__=='__main__':
    jobs=list(itertools.product(['es_cfd','nq_cfd'],[5,15,30],['range','mid']))
    with ProcessPoolExecutor(4) as ex: rows=sum(ex.map(job,jobs),[])
    R=pd.DataFrame(rows); R.to_csv('orb_idx_results.csv',index=False)
    pd.set_option('display.width',250)
    print(R.sort_values('tr_t',ascending=False).head(25).round(3).to_string())

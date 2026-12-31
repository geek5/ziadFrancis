import numpy as np, pandas as pd, sys
import search_entries as s
from strategy import run_strategy
from config import CFG
pd.set_option('display.width', 250)
NPZ = sys.argv[1]
def trades_for(data, entry, tp, cause, htf, session, spread=CFG.spread_bps, slip=CFG.slippage_bps):
    m1, bars, bid, ev = data
    e = ev.copy(); e["tradable"] = s._tradable(ev, cause, htf, session)
    t, _, _ = run_strategy(bars, m1, bid, e, tp_r=tp, entry_mode="fib", entry_fib=entry, sl_mode="level",
                           spread_bps=spread, slippage_bps=slip)
    t["year"] = pd.to_datetime(t.created_time, utc=True).dt.year
    return t
def st(r):
    return pd.Series({"n": len(r), "avgR": r.mean(), "tot": r.sum(), "win%": 100*(r>0).mean(), "t": r.mean()/r.std()*np.sqrt(len(r))})
cands = {"A 78.6% flip TP2": (0.786, 2.0, "flip", "none", "all"),
         "B 78.6% flip H4 TP2": (0.786, 2.0, "flip", "with", "all"),
         "C 78.6% flip TP3": (0.786, 3.0, "flip", "none", "all")}
d15 = s.prepare(NPZ, "15min")
print("== M15, années (R net)")
yr = {}
for k, c in cands.items():
    t = trades_for(d15, *c); yr[k] = t.groupby("year").r_net.sum()
    print(k, st(t.r_net).round(3).to_dict())
print(pd.DataFrame(yr).round(1).to_string())
print("== Voisins Fibonacci (A, TP2, flip, none, all)")
for f in [0.7, 0.75, 0.786, 0.82, 0.85, 0.9]:
    t = trades_for(d15, f, 2.0, "flip", "none", "all"); print(f, st(t.r_net).round(3).to_dict())
print("== Coûts x2 et x3 (A)")
for m in [2, 3]:
    t = trades_for(d15, *cands["A 78.6% flip TP2"], spread=CFG.spread_bps*m, slip=CFG.slippage_bps*m); print(m, st(t.r_net).round(3).to_dict())
print("== Toutes causes (flip+ratchet), 78.6% TP2")
t = trades_for(d15, 0.786, 2.0, "all", "none", "all"); print(st(t.r_net).round(3).to_dict())
for tf in ["5min", "1h"]:
    d = s.prepare(NPZ, tf)
    print(f"== {tf} sans re-réglage")
    for k, c in cands.items():
        t = trades_for(d, *c); print(k, st(t.r_net).round(3).to_dict(), "train", round(t[t.year<2020].r_net.mean(),3), "test", round(t[t.year>=2020].r_net.mean(),3))

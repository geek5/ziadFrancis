"""Deux familles supplémentaires, même protocole (classement 2012-2019, lecture 2020 → fin) :

1. ``orb``  : cassure du range d'ouverture d'une session (Asie 00:00, Londres 07:00, New York 13:30 UTC).
   Range = plus haut / plus bas des ``or_min`` premières minutes ; entrée au marché à la première clôture
   M1 au-delà (dans les 3 h), une seule par session ; SL à l'autre borne ou au milieu ; TP en R
   ou sortie à la fin de la fenêtre (8 h) ; filtre de tendance optionnel.
2. ``b_ifvg`` : setups du candidat B (inversion 15 min, sens H4) ; quand le prix atteint 61,8 % de la jambe,
   on attend un iFVG 5 min dans le sens (≤ 4 h) → marché, SL au PL/PH 15 min, TP en R.

    python strategy_lab.py _cache/xau_m1.npz       # → outputs/lab_orb.csv, outputs/lab_b_ifvg.csv
"""
from __future__ import annotations

import itertools
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

import mtf_entries as mt
import search_entries as se
from config import CFG
from strategy import run_strategy

SESSIONS = {"asia": "00:00", "london": "07:00", "ny": "13:30"}


# ── 1. Cassure du range d'ouverture ─────────────────────────────────────────
def orb_signals(m1: pd.DataFrame, session: str, or_min: int, sl_mode: str, window_h: int = 8,
                entry_h: int = 3) -> pd.DataFrame:
    hhmm = pd.Timedelta(SESSIONS[session] + ":00")
    days = m1.index.normalize().unique()
    H, L, C = (m1[c].to_numpy(float) for c in ("High", "Low", "Close"))
    idx = m1.index
    rows = []
    for d in days:
        s = d + hhmm
        a, b = idx.searchsorted(s), idx.searchsorted(s + pd.Timedelta(minutes=or_min))
        e = idx.searchsorted(s + pd.Timedelta(hours=entry_h))
        if b - a < or_min * 0.6 or e <= b:          # session incomplète (week-end, trous)
            continue
        hi, lo = H[a:b].max(), L[a:b].min()
        c = C[b:e]
        up, dn = np.flatnonzero(c > hi), np.flatnonzero(c < lo)
        k_up = up[0] if len(up) else None
        k_dn = dn[0] if len(dn) else None
        if k_up is None and k_dn is None:
            continue
        if k_dn is None or (k_up is not None and k_up < k_dn):
            k, dr = k_up, 1
        else:
            k, dr = k_dn, -1
        sl = (lo if dr == 1 else hi) if sl_mode == "range" else (hi + lo) / 2
        t = idx[b + k] + pd.Timedelta(minutes=1)        # clôture de la minute de cassure
        rows.append((t, dr, "market", np.nan, sl, t + pd.Timedelta(minutes=1), s + pd.Timedelta(hours=window_h)))
    return pd.DataFrame(rows, columns=["time", "dir", "mode", "price", "sl", "expiry", "exit_by"])


def _daily_trend(m1: pd.DataFrame, times: pd.DatetimeIndex, n: int = 20) -> np.ndarray:
    """+1 si la clôture journalière de la veille est au-dessus de sa moyenne n jours, −1 sinon."""
    dc = m1["Close"].resample("1D").last().dropna()
    tr = np.sign(dc - dc.rolling(n).mean()).shift(1)       # connu au début du jour suivant
    pos = dc.index.searchsorted(times.normalize(), side="right") - 1
    return np.where(pos >= 0, tr.to_numpy()[np.clip(pos, 0, None)], 0)


def orb_job(args):
    cache, session, or_min, sl_mode = args
    m1 = se._load(cache)
    sig = orb_signals(m1, session, or_min, sl_mode)
    t = pd.DatetimeIndex(sig["time"])
    filt = {"none": np.ones(len(sig), bool),
            "daily": _daily_trend(m1, t) == sig["dir"].to_numpy(),
            "m15": mt.htf_trend_at(m1, t, "15min") == sig["dir"].to_numpy(),
            "h4": mt.htf_trend_at(m1, t, "4h") == sig["dir"].to_numpy()}
    rows = []
    for (fname, mask), tp in itertools.product(filt.items(), [1.0, 2.0, 3.0, np.inf]):
        tr = mt.simulate(m1, sig[mask], tp, CFG.spread_bps, CFG.slippage_bps)
        row = dict(session=session, or_min=or_min, sl=sl_mode, filter=fname, tp_r=tp)
        if len(tr):
            st = pd.to_datetime(tr["signal_time"], utc=True)
            row.update(se._stats(tr.loc[st < se.SPLIT, "r_net"], "train"))
            row.update(se._stats(tr.loc[st >= se.SPLIT, "r_net"], "test"))
            row["train_avgR_gross"] = tr.loc[st < se.SPLIT, "r_gross"].mean()
        rows.append(row)
    print(f"  ORB {session} {or_min}m {sl_mode}: {len(sig)} signaux", flush=True)
    return rows


# ── 2. Candidat B + confirmation iFVG 5 min ────────────────────────────────
def b_ifvg(cache, zone_fib=0.618, wait_h=4, tps=(1.5, 2.0, 3.0)):
    m1, bars, bar_id, ev = se.prepare(cache, "15min")
    e = ev.copy(); e["tradable"] = se._tradable(ev, "flip", "with", "all")
    zone, _, _ = run_strategy(bars, m1, bar_id, e, tp_r=2.0, entry_mode="fib", entry_fib=zone_fib,
                              sl_mode="level", spread_bps=CFG.spread_bps, slippage_bps=CFG.slippage_bps)
    base, _, _ = run_strategy(bars, m1, bar_id, e, tp_r=2.0, entry_mode="fib", entry_fib=0.786,
                              sl_mode="level", spread_bps=CFG.spread_bps, slippage_bps=CFG.slippage_bps)
    ifvg = mt.build_signals(m1, "5min", "ifvg").sort_values("time").reset_index(drop=True)
    it = pd.DatetimeIndex(ifvg["time"])
    rows = []
    for _, z in zone.iterrows():                    # z.fill_time = moment où le prix atteint la zone
        t0 = pd.Timestamp(z.fill_time)
        k = it.searchsorted(t0, side="left")
        while k < len(ifvg) and it[k] <= t0 + pd.Timedelta(hours=wait_h):
            if ifvg.at[k, "dir"] == z.dir:
                rows.append((it[k], int(z.dir), "market", np.nan, z.anchor, pd.NaT))
                break
            k += 1
    sig = pd.DataFrame(rows, columns=["time", "dir", "mode", "price", "sl", "expiry"])
    out = []
    for tp in tps:
        tr = mt.simulate(m1, sig, tp, CFG.spread_bps, CFG.slippage_bps)
        st = pd.to_datetime(tr["signal_time"], utc=True)
        out.append(dict(variant=f"B 61,8% + iFVG 5m · TP {tp:g}R", **se._stats(tr.loc[st < se.SPLIT, "r_net"], "train"),
                        **se._stats(tr.loc[st >= se.SPLIT, "r_net"], "test")))
    st = pd.to_datetime(base["created_time"], utc=True)
    out.append(dict(variant="B de référence (78,6 %, TP 2R)", **se._stats(base.loc[st < se.SPLIT, "r_net"], "train"),
                    **se._stats(base.loc[st >= se.SPLIT, "r_net"], "test")))
    return pd.DataFrame(out)


def main(cache):
    t0 = time.time()
    Path("outputs").mkdir(exist_ok=True)
    jobs = [(cache, s, m, sl) for s in SESSIONS for m in (15, 30, 60) for sl in ("range", "mid")]
    rows = []
    with ProcessPoolExecutor(os.cpu_count()) as ex:
        fut_b = ex.submit(b_ifvg, cache)
        for r in ex.map(orb_job, jobs):
            rows += r
        bdf = fut_b.result()
    orb = pd.DataFrame(rows)
    orb.to_csv("outputs/lab_orb.csv", index=False)
    bdf.to_csv("outputs/lab_b_ifvg.csv", index=False)
    print(f"→ outputs/lab_orb.csv, outputs/lab_b_ifvg.csv [{time.time() - t0:.0f}s]")
    return orb, bdf


if __name__ == "__main__":
    main(sys.argv[1])

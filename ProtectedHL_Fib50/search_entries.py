"""Recherche d'une entrée gagnante, sans regarder la période de test.

Toutes les combinaisons de la grille sont jouées sur tout l'historique, mais le CLASSEMENT
se fait uniquement sur les trades créés avant ``SPLIT`` (2012-2019).  Les meilleures sont ensuite
lues sur 2020 → fin des données, période qui n'a servi à aucun choix.

Filtres testés sur les PL/PH (l'ordre n'est posé que si l'événement passe le filtre) :
- cause   : tous / inversions (flip) seulement / décalages (ratchet) seulement ;
- htf     : tendance PH/PL du même indicateur en H4 — aucune / dans le sens / contre ;
- session : toutes heures / 07-17 h UTC (Londres + début New York) / 13-20 h UTC (New York) ;
- min_risk_atr : risque minimal en ATR (évite les stops minuscules mangés par le spread).

    python search_entries.py            # → outputs/search_entries.csv
    PHL_SPLIT=2024-01-01 python search_entries.py _cache/es_cfd_m1.npz 15min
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

from config import CFG
from data import load_m1, make_bars
from protected_hl import run_indicator
from strategy import run_strategy

SPLIT = pd.Timestamp(os.environ.get("PHL_SPLIT", "2020-01-01"), tz="UTC")   # 2024-01-01 pour ES / NQ
HTF = "4h"
SPREAD = float(os.environ.get("PHL_SPREAD", CFG.spread_bps))   # bp ; 10 pour BTC (frais Binance)

GRID = dict(
    entry=["market", 0.382, 0.5, 0.618, 0.786],     # "market" ou niveau de Fibonacci de l'ordre limite
    tp_r=[1.0, 1.5, 2.0, 3.0],
    cause=["all", "flip", "ratchet"],
    htf=["none", "with", "against"],
    session=["all", "07-17", "13-20"],
    min_risk_atr=[0.0, 0.5, 1.0],
)

_G = {}


def _load(cache: str | None):
    if cache and Path(cache).exists():
        z = np.load(cache)
        idx = pd.DatetimeIndex(pd.to_datetime(z["t"], utc=True), name="time")
        return pd.DataFrame({"Open": z["o"], "High": z["h"], "Low": z["l"], "Close": z["c"], "Volume": z["v"]}, index=idx)
    return load_m1(CFG.data_dir, CFG.start_date, CFG.end_date)


def prepare(cache=None, timeframe=None):
    tf = timeframe or CFG.timeframe
    m1 = _load(cache)
    bars, bar_id = make_bars(m1, tf)
    _, events = run_indicator(bars, CFG.piv_left, CFG.piv_right, CFG.lookback)

    # Tendance H4 du même indicateur, connue à la clôture de la bougie H4.
    hbars, _ = make_bars(m1, HTF)
    hstate, _ = run_indicator(hbars, CFG.piv_left, CFG.piv_right, CFG.lookback)
    h = pd.DataFrame({"close_time": hbars.index + pd.Timedelta(HTF), "htf_trend": hstate["trend"].to_numpy()})
    ev = events.copy()
    ev["close_time"] = bars.index[ev["event_bar"]] + pd.Timedelta(tf)
    ev = pd.merge_asof(ev.sort_values("close_time"), h, on="close_time", direction="backward")
    ev["htf_trend"] = ev["htf_trend"].fillna(0)
    ev["dir"] = np.where(ev["kind"] == "PL", 1, -1)
    ev["hour"] = ev["close_time"].dt.hour
    ev = ev.sort_values("event_bar").reset_index(drop=True)
    return m1, bars, bar_id, ev


def _tradable(ev, cause, htf, session):
    ok = np.ones(len(ev), bool)
    if cause != "all":
        ok &= (ev["cause"] == cause).to_numpy() | (ev["cause"] == "init").to_numpy()
    if htf == "with":
        ok &= (ev["htf_trend"] == ev["dir"]).to_numpy()
    elif htf == "against":
        ok &= (ev["htf_trend"] == -ev["dir"]).to_numpy()
    if session == "07-17":
        ok &= ev["hour"].between(7, 16).to_numpy()
    elif session == "13-20":                      # séance New York (indices US)
        ok &= ev["hour"].between(13, 19).to_numpy()
    return ok


def _stats(r: pd.Series, prefix: str) -> dict:
    if len(r) == 0:
        return {f"{prefix}_n": 0}
    loss = -r[r < 0].sum()
    eq = r.cumsum()
    return {f"{prefix}_n": len(r), f"{prefix}_avgR": r.mean(), f"{prefix}_totR": r.sum(),
            f"{prefix}_win%": 100 * (r > 0).mean(),
            f"{prefix}_pf": r[r > 0].sum() / loss if loss > 0 else np.inf,
            f"{prefix}_maxdd": (eq - eq.cummax()).min()}


def run_one(params: dict) -> dict:
    m1, bars, bar_id, ev = _G["data"]
    e = ev.copy()
    e["tradable"] = _tradable(ev, params["cause"], params["htf"], params["session"])
    market = params["entry"] == "market"
    trades, _, _ = run_strategy(
        bars, m1, bar_id, e, tp_r=params["tp_r"],
        entry_mode="market" if market else "fib", entry_fib=0.5 if market else params["entry"],
        sl_mode="level", min_risk_atr=params["min_risk_atr"],
        spread_bps=SPREAD, slippage_bps=CFG.slippage_bps)
    out = dict(params)
    if trades.empty:
        return out
    ct = pd.to_datetime(trades["created_time"], utc=True)
    out.update(_stats(trades.loc[ct < SPLIT, "r_net"], "train"))
    out.update(_stats(trades.loc[ct >= SPLIT, "r_net"], "test"))
    out["train_avgR_gross"] = trades.loc[ct < SPLIT, "r_gross"].mean()
    return out


def _init(cache, timeframe):
    _G["data"] = prepare(cache, timeframe)


def main(cache=None, timeframe=None, workers=None, out="outputs/search_entries.csv", grid=GRID):
    t0 = time.time()
    combos = [dict(zip(grid, v)) for v in itertools.product(*grid.values())]
    print(f"{len(combos)} combinaisons, timeframe {timeframe or CFG.timeframe}")
    rows = []
    with ProcessPoolExecutor(workers or os.cpu_count(), initializer=_init, initargs=(cache, timeframe)) as ex:
        for i, r in enumerate(ex.map(run_one, combos, chunksize=4), 1):
            rows.append(r)
            if i % 50 == 0:
                print(f"  {i}/{len(combos)}  [{time.time() - t0:.0f}s]", flush=True)
    df = pd.DataFrame(rows)
    Path(out).parent.mkdir(exist_ok=True, parents=True)
    df.to_csv(out, index=False)
    print(f"→ {out}  [{time.time() - t0:.0f}s]")
    return df


if __name__ == "__main__":
    main(cache=sys.argv[1] if len(sys.argv) > 1 else None,
         timeframe=sys.argv[2] if len(sys.argv) > 2 else None)

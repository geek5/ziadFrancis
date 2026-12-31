"""Tendance PH/PL en 15 min, entrée sur un timeframe inférieur (5 / 3 / 2 / 1 min).

Biais : tendance de l'indicateur Protected H/L en 15 min, connue à la clôture de la bougie 15 min.
On ne prend que les signaux du petit timeframe dans ce sens.

Déclencheurs (petit timeframe) :
- ``ifvg``  : un FVG CONTRE la tendance est invalidé par une clôture au-delà de sa borne → entrée
              au marché.  SL à l'extrême depuis la formation du FVG.
- ``fvg``   : un FVG DANS le sens de la tendance se forme → ordre limite à son milieu (CE),
              SL à l'extrême de la 1re bougie du FVG, expiration après ``fvg_expiry`` bougies.
- ``choch`` : l'indicateur PH/PL du petit timeframe s'inverse dans le sens du 15 min → entrée au
              marché, SL au nouveau PL/PH.

Simulation sur le M1 (une position à la fois, un nouveau signal remplace l'ordre en attente,
SL prioritaire si SL et TP dans la même minute, gaps exécutés à l'ouverture).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from data import make_bars
from protected_hl import run_indicator


def htf_trend_at(m1: pd.DataFrame, close_times: pd.DatetimeIndex, htf: str = "15min",
                 left: int = 5, right: int = 5, lookback: int = 1500, _cache={}) -> np.ndarray:
    """Tendance PH/PL du timeframe ``htf`` connue à chaque instant de ``close_times``."""
    key = (id(m1), htf)
    if key not in _cache:
        hb, _ = make_bars(m1, htf)
        st, _ = run_indicator(hb, left, right, lookback)
        _cache[key] = pd.Series(st["trend"].to_numpy(), index=hb.index + pd.Timedelta(htf))
    s = _cache[key]
    pos = s.index.searchsorted(close_times, side="right") - 1
    out = np.where(pos >= 0, s.to_numpy()[np.clip(pos, 0, None)], 0)
    return out.astype(int)


def signals_ifvg(bars: pd.DataFrame, tf: str, trend: np.ndarray, max_age: int = 60) -> pd.DataFrame:
    """iFVG : FVG contraire invalidé par une clôture → entrée au marché dans le sens de la tendance."""
    H, L, C = (bars[c].to_numpy(float) for c in ("High", "Low", "Close"))
    close_t = bars.index + pd.Timedelta(tf)
    bear, bull = [], []          # FVG actifs : (barre de formation, borne d'invalidation)
    out = []
    for j in range(2, len(bars)):
        # Invalidation des FVG existants à la clôture de j
        if trend[j] == 1:
            for k, (i0, top) in enumerate(bear):
                if C[j] > top:
                    sl = L[i0:j + 1].min()
                    out.append((close_t[j], 1, "market", np.nan, sl, pd.NaT))
                    bear = bear[k + 1:]
                    break
        elif trend[j] == -1:
            for k, (i0, bot) in enumerate(bull):
                if C[j] < bot:
                    sl = H[i0:j + 1].max()
                    out.append((close_t[j], -1, "market", np.nan, sl, pd.NaT))
                    bull = bull[k + 1:]
                    break
        # Nouveaux FVG formés par (j-2, j-1, j)
        if L[j - 2] > H[j]:
            bear.append((j - 2, L[j - 2]))
        if H[j - 2] < L[j]:
            bull.append((j - 2, H[j - 2]))
        bear = [(i0, v) for i0, v in bear if j - i0 <= max_age][-10:]
        bull = [(i0, v) for i0, v in bull if j - i0 <= max_age][-10:]
    return pd.DataFrame(out, columns=["time", "dir", "mode", "price", "sl", "expiry"])


def signals_fvg(bars: pd.DataFrame, tf: str, trend: np.ndarray, expiry_bars: int = 12) -> pd.DataFrame:
    """FVG dans le sens de la tendance → limite au milieu du FVG, SL à l'extrême de la 1re bougie."""
    H, L = bars["High"].to_numpy(float), bars["Low"].to_numpy(float)
    close_t = bars.index + pd.Timedelta(tf)
    j = np.arange(2, len(bars))
    up = (H[j - 2] < L[j]) & (trend[j] == 1)
    dn = (L[j - 2] > H[j]) & (trend[j] == -1)
    rows = []
    for jj in j[up]:
        rows.append((close_t[jj], 1, "limit", (H[jj - 2] + L[jj]) / 2, L[jj - 2], close_t[jj] + expiry_bars * pd.Timedelta(tf)))
    for jj in j[dn]:
        rows.append((close_t[jj], -1, "limit", (L[jj - 2] + H[jj]) / 2, H[jj - 2], close_t[jj] + expiry_bars * pd.Timedelta(tf)))
    return pd.DataFrame(rows, columns=["time", "dir", "mode", "price", "sl", "expiry"]).sort_values("time")


def signals_choch(bars: pd.DataFrame, tf: str, trend_htf: np.ndarray, left=5, right=5, lookback=1500) -> pd.DataFrame:
    """Inversion PH/PL du petit timeframe dans le sens du 15 min → marché, SL au nouveau niveau."""
    _, ev = run_indicator(bars, left, right, lookback)
    ev = ev[ev["cause"] == "flip"]
    d = np.where(ev["kind"] == "PL", 1, -1)
    ok = trend_htf[ev["event_bar"].to_numpy()] == d
    ev, d = ev[ok], d[ok]
    t = bars.index[ev["event_bar"].to_numpy()] + pd.Timedelta(tf)
    return pd.DataFrame({"time": t, "dir": d, "mode": "market", "price": np.nan,
                         "sl": ev["price"].to_numpy(), "expiry": pd.NaT})


def simulate(m1: pd.DataFrame, sig: pd.DataFrame, tp_r: float, spread_bps=1.0, slippage_bps=0.1,
             min_risk: float = 0.0) -> pd.DataFrame:
    """Joue les signaux sur le M1.  Un signal daté t (clôture de bougie) agit dès la minute qui ouvre à t."""
    mo, mh, ml, mc = (m1[c].to_numpy(float) for c in ("Open", "High", "Low", "Close"))
    mt = m1.index
    sig = sig.sort_values("time").reset_index(drop=True)
    start = mt.searchsorted(pd.DatetimeIndex(sig["time"]), side="left")
    exp_idx = np.where(sig["expiry"].isna(), len(mt) + 1,
                       mt.searchsorted(pd.DatetimeIndex(sig["expiry"].fillna(mt[-1])), side="left"))
    sd, smode, sprice, ssl = sig["dir"].to_numpy(), sig["mode"].to_numpy(), sig["price"].to_numpy(), sig["sl"].to_numpy()
    # Sortie forcée optionnelle (colonne « exit_by ») : clôture au prix d'ouverture de la minute ≥ exit_by.
    if "exit_by" in sig:
        xby = np.where(sig["exit_by"].isna(), len(mt) + 1,
                       mt.searchsorted(pd.DatetimeIndex(sig["exit_by"].fillna(mt[-1])), side="left"))
    else:
        xby = np.full(len(sig), len(mt) + 1)
    stp = sig["tp"].to_numpy() if "tp" in sig else np.full(len(sig), np.nan)
    cost = (spread_bps + 2 * slippage_bps) / 1e4
    trades = []
    pend = None   # index du signal en attente
    pos = None
    k = 0
    n_sig = len(sig)
    for i in range(len(mt)):
        while k < n_sig and start[k] <= i:
            if pos is None:
                pend = k
            k += 1
        if pos is None and pend is not None:
            if i >= exp_idx[pend]:
                pend = None
            else:
                d = sd[pend]
                if smode[pend] == "market":
                    fill = mo[i]
                else:
                    e = sprice[pend]
                    hit = ml[i] <= e if d == 1 else mh[i] >= e
                    fill = (min(mo[i], e) if d == 1 else max(mo[i], e)) if hit else None
                if fill is not None:
                    sl = ssl[pend]
                    risk = (fill - sl) * d
                    if risk <= max(min_risk, 1e-9):
                        pend = None
                    else:
                        tp = stp[pend] if not np.isnan(stp[pend]) else fill + d * tp_r * risk
                        pos = dict(sig=pend, dir=d, entry=fill, sl=sl, tp=tp, risk=risk,
                                   fill_time=mt[i], signal_time=sig.at[pend, "time"], xby=xby[pend])
                        pend = None
                        if (ml[i] <= sl) if d == 1 else (mh[i] >= sl):
                            trades.append({**pos, "exit_time": mt[i], "exit_price": sl, "exit_reason": "SL"}); pos = None
                        continue
        if pos is not None:
            d, sl, tp = pos["dir"], pos["sl"], pos["tp"]
            ex = None
            if i >= pos["xby"]:
                ex = (mo[i], "time")
            elif d == 1:
                if mo[i] <= sl: ex = (mo[i], "SL_gap")
                elif mo[i] >= tp: ex = (mo[i], "TP_gap")
                elif ml[i] <= sl: ex = (sl, "SL")
                elif mh[i] >= tp: ex = (tp, "TP")
            else:
                if mo[i] >= sl: ex = (mo[i], "SL_gap")
                elif mo[i] <= tp: ex = (mo[i], "TP_gap")
                elif mh[i] >= sl: ex = (sl, "SL")
                elif ml[i] <= tp: ex = (tp, "TP")
            if ex:
                trades.append({**pos, "exit_time": mt[i], "exit_price": ex[0], "exit_reason": ex[1]})
                pos = None
    t = pd.DataFrame(trades)
    if len(t):
        g = (t["exit_price"] - t["entry"]) * t["dir"]
        t["r_gross"] = g / t["risk"]
        t["r_net"] = (g - t["entry"] * cost) / t["risk"]
    return t


def build_signals(m1, tf, trigger, htf="15min"):
    bars, _ = make_bars(m1, tf)
    close_t = bars.index + pd.Timedelta(tf)
    trend = htf_trend_at(m1, close_t, htf)
    if trigger == "ifvg":
        return signals_ifvg(bars, tf, trend)
    if trigger == "fvg":
        return signals_fvg(bars, tf, trend)
    if trigger == "choch":
        return signals_choch(bars, tf, trend)
    raise ValueError(trigger)

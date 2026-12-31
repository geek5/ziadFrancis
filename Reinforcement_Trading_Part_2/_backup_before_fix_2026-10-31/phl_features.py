"""Features d'observation tirées de l'indicateur « Protected Highs & Lows » (port Python du Pine,
voir ``protected_hl.py`` — copie de ``../ProtectedHL_Fib50/protected_hl.py``).

Toutes les valeurs de la barre t ne dépendent que des barres ≤ t (l'indicateur tourne à la clôture,
les pivots ne sont connus qu'après ``right`` barres) : aucune fuite, vérifié par ``leakage_checks.py``.

Différence avec le backtest ``ProtectedHL_Fib50`` : l'ordre intrabar (le plus haut s'est-il formé après
le plus bas ?) n'est pas lu dans le M1 mais déduit de la couleur de la bougie (haussière → plus bas puis
plus haut).  Ça ne change que de rares cas d'égalité ; en échange les features se calculent à partir des
seules barres de décision, comme les autres.

Features (préfixe ``phl_``) :
- ``phl_trend``          : +1 haussier (protected low actif), −1 baissier (protected high actif), 0 avant le 1er signal.
- ``phl_dist_atr``       : (Close − niveau protégé actif) / ATR, borné à ±20.
- ``phl_leg_pos``        : position dans la jambe actuelle, 0 = sur le niveau protégé, 1 = sur l'extrême de la
                           jambe (plus haut depuis le PL, plus bas depuis le PH).  0,214 = retracement de 78,6 %.
- ``phl_since_flip``     : log(1 + barres depuis la dernière inversion de tendance) / log(1 + 500), borné à 1.
- ``phl_ratchet_recent`` : 1 si le niveau a été décalé (ratchet) sur cette barre ou l'une des 3 précédentes.
- ``phl_trend_htf``      : tendance du même indicateur sur ``htf`` (H4 par défaut), connue à la clôture de la
                           dernière bougie ``htf`` terminée.
"""
from __future__ import annotations

from typing import List, Tuple

import numpy as np
import pandas as pd

from protected_hl import run_indicator

PHL_COLS = ["phl_trend", "phl_dist_atr", "phl_leg_pos", "phl_since_flip", "phl_ratchet_recent", "phl_trend_htf"]


def _with_intrabar_order(bars: pd.DataFrame) -> pd.DataFrame:
    b = bars[["Open", "High", "Low", "Close"]].copy()
    bull = (b["Close"] >= b["Open"]).to_numpy()
    b["hi_after_lo"] = bull          # bougie haussière : le plus bas d'abord, le plus haut ensuite
    b["lo_after_hi"] = ~bull
    return b


def _resample_closed_right(df: pd.DataFrame, rule: str) -> pd.DataFrame:
    """Même convention que data_loader.resample_ohlcv : index = heure de clôture."""
    out = df.resample(rule, label="right", closed="right").agg(
        {"Open": "first", "High": "max", "Low": "min", "Close": "last"})
    return out.dropna()


def _leg_position(high, low, close, trend, prot_hi, prot_lo, prot_hi_bar, prot_lo_bar) -> np.ndarray:
    """Position du Close dans la jambe niveau protégé → extrême depuis ce niveau."""
    n = len(close)
    pos = np.full(n, np.nan)
    ext = np.nan
    key = None
    for b in range(n):
        if trend[b] == 1 and not np.isnan(prot_lo[b]):
            k = (1, int(prot_lo_bar[b]))
            if k != key:                       # nouveau niveau : extrême recalculé depuis sa bougie
                key, ext = k, high[k[1]:b + 1].max()
            else:
                ext = max(ext, high[b])
            leg = ext - prot_lo[b]
            pos[b] = (close[b] - prot_lo[b]) / leg if leg > 0 else 0.0
        elif trend[b] == -1 and not np.isnan(prot_hi[b]):
            k = (-1, int(prot_hi_bar[b]))
            if k != key:
                key, ext = k, low[k[1]:b + 1].min()
            else:
                ext = min(ext, low[b])
            leg = prot_hi[b] - ext
            pos[b] = (prot_hi[b] - close[b]) / leg if leg > 0 else 0.0
        else:
            key = None
    return pos


def add_phl_features(out: pd.DataFrame, atr: pd.Series, left: int = 5, right: int = 5,
                     lookback: int = 1500, htf: str | None = "4h") -> Tuple[pd.DataFrame, List[str]]:
    """Ajoute les colonnes ``phl_*`` à ``out`` (barres de décision, index = clôture)."""
    bars = _with_intrabar_order(out)
    st, ev = run_indicator(bars, left, right, lookback)
    trend = st["trend"].to_numpy()
    prot_hi, prot_lo = st["prot_hi"].to_numpy(), st["prot_lo"].to_numpy()
    level = np.where(trend == 1, prot_lo, np.where(trend == -1, prot_hi, np.nan))
    a = atr.replace(0, np.nan).to_numpy()
    H, L, C = (out[c].to_numpy(float) for c in ("High", "Low", "Close"))

    out["phl_trend"] = trend
    out["phl_dist_atr"] = np.clip((C - level) / a, -20, 20)
    out["phl_dist_atr"] = out["phl_dist_atr"].fillna(0.0)
    out["phl_leg_pos"] = np.clip(_leg_position(H, L, C, trend, prot_hi, prot_lo,
                                               st["prot_hi_bar"].to_numpy(), st["prot_lo_bar"].to_numpy()), -2, 3)
    out["phl_leg_pos"] = out["phl_leg_pos"].fillna(0.0)

    n = len(out)
    flip_bar = np.full(n, np.nan)
    rat = np.zeros(n)
    if len(ev):
        fb = ev.loc[ev["cause"].isin(["flip", "init"]), "event_bar"].to_numpy()
        flip_bar[fb] = fb
        rb = ev.loc[ev["cause"] == "ratchet", "event_bar"].to_numpy()
        rat[rb] = 1.0
    last_flip = pd.Series(flip_bar).ffill().to_numpy()
    since = np.arange(n) - last_flip
    out["phl_since_flip"] = np.where(np.isnan(since), 1.0, np.minimum(np.log1p(since) / np.log1p(500), 1.0))
    out["phl_ratchet_recent"] = pd.Series(rat).rolling(4, min_periods=1).max().to_numpy()

    if htf:
        hb = _resample_closed_right(out, htf)
        hst, _ = run_indicator(_with_intrabar_order(hb), left, right, lookback)
        # Une bougie htf d'index (= clôture) ≤ t est terminée à t.  La dernière bougie d'une série tronquée
        # peut être incomplète, mais son index est > t pour toute barre t qu'elle couvre : jamais utilisée.
        h = hst["trend"]
        out["phl_trend_htf"] = h.reindex(out.index, method="ffill").fillna(0).to_numpy()
    else:
        out["phl_trend_htf"] = 0.0
    return out, list(PHL_COLS)

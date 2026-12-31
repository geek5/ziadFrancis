"""Features de contexte classiques en trading algorithmique, absentes des 25 d'origine (config.use_context_features).

Tout est causal (barres ≤ t ; niveaux journaliers / hebdomadaires de la période PRÉCÉDENTE, déjà terminée).
Distances en ATR bornées à ±10.

- pdh_dist, pdl_dist   : distance au plus haut / plus bas de la veille (jour UTC).
- pwh_dist, pwl_dist   : distance au plus haut / plus bas de la semaine précédente.
- day_pos              : position du prix dans le range du jour en cours (0 = plus bas, 1 = plus haut).
- ret24_atr, ret120_atr: rendement sur 24 et 120 barres, en ATR (contexte de tendance longue).
- adx14                : force de tendance (ADX / 100).
- er20                 : efficiency ratio de Kaufman sur 20 barres (1 = mouvement en ligne droite, 0 = bruit).
- vol_pct500           : rang de la volatilité (ATR / prix) parmi les 500 dernières barres (0 à 1).
- round_dist           : distance au niveau rond le plus proche (multiple de ``round_step``, 10 $ pour l'or), en ATR.
- autocorr20           : autocorrélation des rendements 1 barre sur 20 barres (régime de retour à la moyenne / momentum).
"""
from __future__ import annotations

from typing import List, Tuple

import numpy as np
import pandas as pd

CONTEXT_COLS = ["pdh_dist", "pdl_dist", "pwh_dist", "pwl_dist", "day_pos", "ret24_atr", "ret120_atr",
                "adx14", "er20", "vol_pct500", "round_dist", "autocorr20"]


def _prev_period_levels(df: pd.DataFrame, bar_td: pd.Timedelta, rule: str):
    """Plus haut / plus bas de la période calendaire précédente (jour ou semaine UTC, selon l'heure d'ouverture)."""
    day = (df.index - bar_td).floor("D")
    key = day if rule == "D" else day - pd.to_timedelta(day.weekday, unit="D")      # lundi de la semaine
    hi = df["High"].groupby(np.asarray(key)).max()
    lo = df["Low"].groupby(np.asarray(key)).min()
    prev_hi = hi.shift(1).reindex(np.asarray(key)).to_numpy()
    prev_lo = lo.shift(1).reindex(np.asarray(key)).to_numpy()
    return prev_hi, prev_lo, np.asarray(key)


def _adx(df: pd.DataFrame, n: int = 14) -> pd.Series:
    h, l, c = df["High"], df["Low"], df["Close"]
    up, dn = h.diff(), -l.diff()
    pdm = np.where((up > dn) & (up > 0), up, 0.0)
    ndm = np.where((dn > up) & (dn > 0), dn, 0.0)
    tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
    a = lambda x: pd.Series(x, index=df.index).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    atr = a(tr)
    pdi, ndi = 100 * a(pdm) / atr, 100 * a(ndm) / atr
    dx = 100 * (pdi - ndi).abs() / (pdi + ndi).replace(0, np.nan)
    return dx.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()


def add_context_features(out: pd.DataFrame, atr: pd.Series, round_step: float = 10.0) -> Tuple[pd.DataFrame, List[str]]:
    df = out[["Open", "High", "Low", "Close"]].astype(float)
    C = df["Close"].to_numpy()
    a = atr.replace(0, np.nan).to_numpy()
    bar_td = pd.Timedelta(pd.Series(df.index).diff().median())
    clip = lambda x: np.clip(np.where(np.isfinite(x), x, 0.0), -10, 10)

    for tag, rule in (("d", "D"), ("w", "W")):
        ph, pl, key = _prev_period_levels(df, bar_td, rule)
        out[f"p{tag}h_dist"] = clip((ph - C) / a)
        out[f"p{tag}l_dist"] = clip((pl - C) / a)
        if rule == "D":
            day_hi = df["High"].groupby(key).cummax().to_numpy()
            day_lo = df["Low"].groupby(key).cummin().to_numpy()
            rng = day_hi - day_lo
            out["day_pos"] = np.where(rng > 0, (C - day_lo) / np.where(rng > 0, rng, 1), 0.5)

    close = df["Close"]
    out["ret24_atr"] = clip((close - close.shift(24)).to_numpy() / a)
    out["ret120_atr"] = clip((close - close.shift(120)).to_numpy() / a / 3)     # /3 : reste dans ±10 la plupart du temps
    out["adx14"] = (_adx(df) / 100).fillna(0).to_numpy()
    move = (close - close.shift(20)).abs()
    path = close.diff().abs().rolling(20).sum()
    out["er20"] = (move / path.replace(0, np.nan)).fillna(0).to_numpy()
    vol = atr / close
    out["vol_pct500"] = vol.rolling(500, min_periods=100).rank(pct=True).fillna(0.5).to_numpy()
    out["round_dist"] = clip((np.round(C / round_step) * round_step - C) / a)
    r = np.log(close).diff()
    out["autocorr20"] = r.rolling(20).corr(r.shift(1)).fillna(0).clip(-1, 1).to_numpy()

    for c in CONTEXT_COLS:
        out[c] = pd.to_numeric(out[c], errors="coerce").fillna(0.0)
    return out, list(CONTEXT_COLS)

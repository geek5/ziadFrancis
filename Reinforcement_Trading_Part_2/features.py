from __future__ import annotations

from typing import List, Tuple

import numpy as np
import pandas as pd


def true_range(df: pd.DataFrame) -> pd.Series:
    """True Range : plus grand écart entre High-Low et les écarts à la clôture précédente."""
    prev_close = df["Close"].shift(1)
    tr = pd.concat([
        df["High"] - df["Low"],
        (df["High"] - prev_close).abs(),
        (df["Low"] - prev_close).abs(),
    ], axis=1).max(axis=1)
    return tr


def atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    """Average True Range (moyenne exponentielle de Wilder) sur n périodes."""
    return true_range(df).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()


def rsi(close: pd.Series, n: int = 14) -> pd.Series:
    """RSI de Wilder sur n périodes ; vaut 50 (neutre) là où il est indéfini."""
    delta = close.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    avg_loss = loss.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    rs = avg_gain / avg_loss.replace(0, np.nan)
    out = 100 - (100 / (1 + rs))
    return out.fillna(50.0)


def add_time_features(df: pd.DataFrame) -> pd.DataFrame:
    """Ajoute des features cycliques (heure, jour de semaine) et des indicateurs de sessions de marché (UTC)."""
    out = df.copy()
    idx_local = out.index
    idx_utc = idx_local.tz_convert("UTC") if idx_local.tz is not None else idx_local.tz_localize("UTC")

    # Heure locale du broker pour les cycles jour/semaine
    minute_of_day = idx_local.hour * 60 + idx_local.minute
    day_of_week = idx_local.dayofweek

    # Encodage sin/cos pour que minuit et 23h59 restent proches
    out["tod_sin"] = np.sin(2 * np.pi * minute_of_day / 1440.0)
    out["tod_cos"] = np.cos(2 * np.pi * minute_of_day / 1440.0)
    out["dow_sin"] = np.sin(2 * np.pi * day_of_week / 7.0)
    out["dow_cos"] = np.cos(2 * np.pi * day_of_week / 7.0)

    # Sessions de marché (heures UTC ; Londres et New York se chevauchent de 13h à 16h)
    h_utc = idx_utc.hour
    out["session_asia"] = ((h_utc >= 0) & (h_utc < 7)).astype(int)
    out["session_london"] = ((h_utc >= 7) & (h_utc < 16)).astype(int)
    out["session_newyork"] = ((h_utc >= 13) & (h_utc < 22)).astype(int)
    out["session_london_ny_overlap"] = ((h_utc >= 13) & (h_utc < 16)).astype(int)
    return out


def add_stationary_features(df: pd.DataFrame, atr_period: int = 14, rsi_period: int = 14) -> Tuple[pd.DataFrame, List[str]]:
    """Ajoute des indicateurs techniques causaux et des features stationnaires/relatives.

    Retourne : (DataFrame de features, liste des colonnes destinées à l'observation ML/RL)
    """
    out = df.copy()

    # Indicateurs causaux bruts.
    out["atr"] = atr(out, atr_period)
    out["ema20"] = out["Close"].ewm(span=20, adjust=False, min_periods=20).mean()
    out["ema50"] = out["Close"].ewm(span=50, adjust=False, min_periods=50).mean()
    out["ema200"] = out["Close"].ewm(span=200, adjust=False, min_periods=200).mean()
    out["rsi14"] = rsi(out["Close"], rsi_period)

    ema12 = out["Close"].ewm(span=12, adjust=False, min_periods=12).mean()
    ema26 = out["Close"].ewm(span=26, adjust=False, min_periods=26).mean()
    out["macd"] = ema12 - ema26
    out["macd_signal"] = out["macd"].ewm(span=9, adjust=False, min_periods=9).mean()
    out["macd_hist"] = out["macd"] - out["macd_signal"]

    bb_mid = out["Close"].rolling(20, min_periods=20).mean()
    bb_std = out["Close"].rolling(20, min_periods=20).std()
    out["bb_mid"] = bb_mid
    out["bb_upper"] = bb_mid + 2 * bb_std
    out["bb_lower"] = bb_mid - 2 * bb_std
    out["bb_width"] = out["bb_upper"] - out["bb_lower"]

    # Évite la division par zéro.
    eps = 1e-12
    a = out["atr"].replace(0, np.nan)

    # Tendance / distance à la moyenne.
    out["close_ema20_atr"] = (out["Close"] - out["ema20"]) / (a + eps)
    out["close_ema50_atr"] = (out["Close"] - out["ema50"]) / (a + eps)
    out["close_ema200_atr"] = (out["Close"] - out["ema200"]) / (a + eps)
    out["ema20_ema50_atr"] = (out["ema20"] - out["ema50"]) / (a + eps)
    # SUPPRIMÉ (audit de colinéarité 2026-06-02) : |r|=0.96 avec close_ema50_atr et
    # 0.93 avec ema20_ema50_atr — les features de distance aux EMA encodent déjà la pente
    # de la tendance ; celle-ci ajoutait une capacité redondante qui favorisait le surapprentissage.
    # out["ema50_slope5_atr"] = (out["ema50"] - out["ema50"].shift(5)) / (a + eps)

    # Momentum.
    # SUPPRIMÉ : |r|=0.98 avec close_ema20_atr (0.95 avec close_ema50_atr) — le RSI et
    # la distance à la moyenne portaient essentiellement la même information sur ces données.
    # out["rsi_centered"] = out["rsi14"] - 50.0
    out["macd_hist_atr"] = out["macd_hist"] / (a + eps)
    # SUPPRIMÉ : |r|=1.00 avec ret5_atr — roc5_atr a la formule identique
    # ((Close - Close.shift(5)) / atr), c'était donc un pur doublon de ret5_atr.
    # out["roc5_atr"] = (out["Close"] - out["Close"].shift(5)) / (a + eps)
    out["roc20_atr"] = (out["Close"] - out["Close"].shift(20)) / (a + eps)

    # Régime de volatilité.
    out["atr_close"] = out["atr"] / out["Close"]
    atr_fast = out["atr"].ewm(span=5, adjust=False, min_periods=5).mean()
    atr_slow = out["atr"].ewm(span=30, adjust=False, min_periods=30).mean()
    out["atr_fast_slow"] = atr_fast / atr_slow.replace(0, np.nan)
    out["bb_width_close"] = out["bb_width"] / out["Close"]

    # Forme de la bougie.
    # SUPPRIMÉ : |r|=1.00 avec ret1_atr — sur une série intraday sans gaps, Open[t] ≈
    # Close[t-1] ; le corps (Close-Open) et le rendement sur 1 barre étaient donc des doublons.
    # out["body_atr"] = (out["Close"] - out["Open"]) / (a + eps)
    out["range_atr"] = (out["High"] - out["Low"]) / (a + eps)
    candle_range = (out["High"] - out["Low"]).replace(0, np.nan)
    out["upper_wick_ratio"] = (out["High"] - out[["Open", "Close"]].max(axis=1)) / candle_range
    out["lower_wick_ratio"] = (out[["Open", "Close"]].min(axis=1) - out["Low"]) / candle_range

    # Microstructure / mouvements récents.
    for k in range(1, 6):
        out[f"ret{k}_atr"] = (out["Close"] - out["Close"].shift(k)) / (a + eps)

    out = add_time_features(out)

    # Colonnes d'observation pour le ML/RL.  Quatre features très colinéaires ont été
    # supprimées lors de l'audit du 2026-06-02 (voir les notes SUPPRIMÉ ci-dessus) : ema50_slope5_atr,
    # rsi_centered, roc5_atr, body_atr.  Il reste 25 features.
    feature_cols = [
        "close_ema20_atr", "close_ema50_atr", "close_ema200_atr",
        "ema20_ema50_atr",                       # ema50_slope5_atr supprimée (|r|=0.96)
        "macd_hist_atr", "roc20_atr",            # rsi_centered (|r|=0.98), roc5_atr (|r|=1.00) supprimées
        "atr_close", "atr_fast_slow", "bb_width_close",
        "range_atr", "upper_wick_ratio", "lower_wick_ratio",   # body_atr (|r|=1.00) supprimée
        "ret1_atr", "ret2_atr", "ret3_atr", "ret4_atr", "ret5_atr",
        "tod_sin", "tod_cos", "dow_sin", "dow_cos",
        "session_asia", "session_london", "session_newyork", "session_london_ny_overlap",
    ]

    # Indicateur Protected Highs & Lows (config.use_phl_features) : tendance, distance au niveau protégé,
    # position dans la jambe, inversion / décalage récents, tendance H4.  Voir phl_features.py.
    from config import CFG
    if getattr(CFG, "use_phl_features", False):
        from phl_features import add_phl_features
        out, phl_cols = add_phl_features(out, out["atr"], left=CFG.phl_left, right=CFG.phl_right,
                                         lookback=CFG.phl_lookback, htf=CFG.phl_htf)
        feature_cols += phl_cols
    # Concepts des autres scripts Pine (FVG / iFVG, order blocks, sweeps de session, MSS, turtle soup,
    # Donchian, NR7, choc, RSI, VWAP, second entry…) : config.use_pine_features, voir pine_features.py.
    if getattr(CFG, "use_pine_features", False):
        from pine_features import add_pine_features
        out, pine_cols = add_pine_features(out, out["atr"], groups=getattr(CFG, "pine_groups", None))
        feature_cols += pine_cols
    # Contexte classique : niveaux de la veille / semaine précédente, ADX, efficiency ratio, régime de volatilité,
    # niveaux ronds, autocorrélation…  config.use_context_features, voir context_features.py.
    if getattr(CFG, "use_context_features", False):
        from context_features import add_context_features
        out, ctx_cols = add_context_features(out, out["atr"], round_step=getattr(CFG, "round_step", 10.0))
        feature_cols += ctx_cols

    out[feature_cols] = out[feature_cols].replace([np.inf, -np.inf], np.nan)
    return out, feature_cols


def prepare_feature_frame(df: pd.DataFrame, warmup_bars: int = 250, atr_period: int = 14, rsi_period: int = 14):
    """Calcule les features, retire les barres de warmup et les lignes incomplètes."""
    feat, feature_cols = add_stationary_features(df, atr_period=atr_period, rsi_period=rsi_period)
    feat = feat.iloc[warmup_bars:].copy()
    feat = feat.dropna(subset=feature_cols + ["atr", "ema20", "ema50", "ema200"])
    return feat, feature_cols

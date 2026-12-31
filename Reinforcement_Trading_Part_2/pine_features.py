"""Features d'observation tirées des scripts Pine de « pine indicateurs » (config.use_pine_features).

Chaque famille reprend la DÉTECTION d'un ou plusieurs scripts (pas leur simulateur d'ordres, leurs tableaux
ni leurs dessins) et la transforme en nombres bornés que l'agent peut lire à chaque barre de décision.
Tout est causal : une valeur de la barre t n'utilise que les barres ≤ t (pivots confirmés après leurs
bougies de droite, FVG formés sur t-2..t, niveaux de session déjà terminés).  ``leakage_checks.py`` le vérifie.

Distances en ATR bornées à ±DMAX ; « absent » = DMAX.  Signaux « récents » : ±1 pendant RECENT barres.

| Colonnes                                   | Scripts Pine d'origine                                                   |
|--------------------------------------------|---------------------------------------------------------------------------|
| fvg_bull_dist, fvg_bear_dist               | first_presented_fvg, 62%, session_sweep_fvg_sim, htf_fvg_ltf_fvg_sim       |
| fvg_h4_bull_dist, fvg_h4_bear_dist,        | htf_fvg (FVG HTF ×3), htf_fvg_ltf_fvg_sim                                 |
| fvg_d_bull_dist, fvg_d_bear_dist           |                                                                           |
| ifvg_recent                                | first_presented_ifvg, ict_breakaway_gap (IFVG)                            |
| bag_recent                                 | ict_breakaway_gap (FVG avec displacement juste après une cassure de swing) |
| ob_bull_dist, ob_bear_dist,                | orderbloc (LuxAlgo), htf_order_blocks, ob_retest_sim, session_sweep_ob_sim |
| ob_h4_bull_dist, ob_h4_bear_dist           |                                                                           |
| asia_hi_dist, asia_lo_dist,                | session_sweep_fvg_sim / _ob_sim, 62%, amine_ny_am_sweep_mss_fvg            |
| lndn_hi_dist, lndn_lo_dist, sweep_recent   |                                                                           |
| mss_trend, mss_recent                      | mss_sweep_killzone, amine_ny_am_sweep_mss_fvg, price action (CHoCH/BOS)   |
| tsoup_recent                               | turtel soup (faux dépassement d'un pivot 1/1 puis retour)                 |
| donch20_pos, donch55_pos, donch_break      | turtle_strategy_eugene (canaux 20 / 55, sorties 10 / 20)                  |
| nr7, nr7_break                             | nr7_breakout_ny                                                           |
| shock_z                                    | capitulation_rebound (rendement / volatilité des barres précédentes)      |
| rsi_cross_recent, rsi_ma_diff              | session_rsi (sortie de survente / surachat, RSI − sa moyenne 9)            |
| rsi_div_recent                             | rsi_div_fvg_sim (divergence RSI, pivots 5 / 2, seuils 70 / 30)              |
| vwap_z, vwap_slope, rel_volume             | vwap_volume_sim (VWAP de séance ± σ, volume relatif 20)                    |
| second_entry                               | Second Entry Indicator, second_entry_sim (H1/H2, L1/L2 sur l'EMA 20)        |
| prev_bar_pos                               | candle15_sim (retracement de la bougie précédente)                        |

Non repris : breakout_oi_strategy (il faut l'open interest des futures crypto, absent pour l'or).
Sessions en heure de New York comme dans les scripts : ASIA 20:00-00:00, LNDN 02:00-05:00.
"""
from __future__ import annotations

from typing import List, Tuple

import numpy as np
import pandas as pd

DMAX = 10.0
RECENT = 3


# ── Outils ─────────────────────────────────────────────────────────────────────
def _pivots(x_hi: np.ndarray, x_lo: np.ndarray, left: int, right: int):
    """ta.pivothigh / ta.pivotlow : valeur connue à la barre p + right."""
    n = len(x_hi)
    ph = np.full(n, np.nan)
    pl = np.full(n, np.nan)
    for p in range(left, n - right):
        h, l = x_hi[p], x_lo[p]
        if h > x_hi[p - left:p].max() and h >= x_hi[p + 1:p + right + 1].max():
            ph[p + right] = h
        if l < x_lo[p - left:p].min() and l <= x_lo[p + 1:p + right + 1].min():
            pl[p + right] = l
    return ph, pl


def _recent(sig: np.ndarray, k: int = RECENT) -> np.ndarray:
    """Garde le dernier signal ±1 pendant k barres (0 sinon)."""
    out = np.zeros(len(sig))
    last, age = 0.0, k
    for i, s in enumerate(sig):
        if s != 0:
            last, age = float(np.sign(s)), 0
        else:
            age += 1
        out[i] = last if age < k else 0.0
    return out


def _dist(level: np.ndarray, close: np.ndarray, atr: np.ndarray) -> np.ndarray:
    d = (level - close) / atr
    return np.clip(np.where(np.isfinite(d), d, DMAX), -DMAX, DMAX)


def _resample(df: pd.DataFrame, rule: str) -> pd.DataFrame:
    """Même convention que data_loader.resample_ohlcv (index = clôture)."""
    return df.resample(rule, label="right", closed="right").agg(
        {"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"}).dropna()


def _to_decision(values: pd.DataFrame, index: pd.DatetimeIndex, fill: float) -> pd.DataFrame:
    """Valeurs d'un timeframe supérieur, connues à la clôture de leur bougie, recopiées sur les barres de décision.
    La bougie supérieure en cours a un index (= clôture) futur : elle n'est jamais lue avant d'être terminée."""
    return values.reindex(index, method="ffill").fillna(fill)


def _atr(df: pd.DataFrame, n: int = 14) -> np.ndarray:
    pc = df["Close"].shift(1)
    tr = pd.concat([df["High"] - df["Low"], (df["High"] - pc).abs(), (df["Low"] - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False, min_periods=n).mean().replace(0, np.nan).to_numpy()


# ── FVG / iFVG / breakaway gap ────────────────────────────────────────────────
def fvg_levels(df: pd.DataFrame, max_active: int = 150):
    """FVG non mitigés les plus proches (mitigation à la mèche, comme htf_fvg) et inversions (iFVG).

    Haussier : low[t] > high[t-2], zone [high[t-2], low[t]], mitigé quand un low passe sous son bas.
    Baissier : high[t] < low[t-2], zone [high[t], low[t-2]], mitigé quand un high passe au-dessus de son haut.
    iFVG : clôture qui traverse un FVG contraire encore actif (≤ 60 barres)."""
    H, L, C = (df[c].to_numpy(float) for c in ("High", "Low", "Close"))
    n = len(df)
    bull_top = np.full(n, np.nan)   # bord haut du FVG haussier le plus proche sous le prix
    bear_bot = np.full(n, np.nan)   # bord bas du FVG baissier le plus proche au-dessus
    ifvg = np.zeros(n)
    bulls, bears = [], []           # (barre, bas, haut)
    for t in range(n):
        if t >= 2:
            if L[t] > H[t - 2]:
                bulls.append((t, H[t - 2], L[t]))
            if H[t] < L[t - 2]:
                bears.append((t, H[t], L[t - 2]))
        # iFVG : clôture à travers un FVG contraire récent (formé avant t)
        for k in range(len(bears) - 1, -1, -1):
            b, lo, hi = bears[k]
            if b < t and t - b <= 60 and C[t] > hi:
                ifvg[t] = 1
                break
        if ifvg[t] == 0:
            for k in range(len(bulls) - 1, -1, -1):
                b, lo, hi = bulls[k]
                if b < t and t - b <= 60 and C[t] < lo:
                    ifvg[t] = -1
                    break
        bulls = [z for z in bulls if L[t] >= z[1] or z[0] == t][-max_active:]
        bears = [z for z in bears if H[t] <= z[2] or z[0] == t][-max_active:]
        below = [z[2] for z in bulls if z[2] <= C[t]]
        above = [z[1] for z in bears if z[1] >= C[t]]
        if below:
            bull_top[t] = max(below)
        if above:
            bear_bot[t] = min(above)
    return bull_top, bear_bot, ifvg


def breakaway_gap(df: pd.DataFrame, atr: np.ndarray, piv: int = 3, disp_mult: float = 1.0, max_after: int = 3):
    """ict_breakaway_gap : cassure d'un swing (clôture au-delà) suivie, ≤ max_after barres, d'un FVG dont la bougie
    du milieu a un corps ≥ disp_mult × ATR."""
    O, H, L, C = (df[c].to_numpy(float) for c in ("Open", "High", "Low", "Close"))
    ph, pl = _pivots(H, L, piv, piv)
    n = len(df)
    out = np.zeros(n)
    sw_h = sw_l = np.nan
    brk_up = brk_dn = -10 ** 9
    for t in range(n):
        if not np.isnan(ph[t]):
            sw_h = ph[t]
        if not np.isnan(pl[t]):
            sw_l = pl[t]
        if not np.isnan(sw_h) and C[t] > sw_h:
            brk_up, sw_h = t, np.nan
        if not np.isnan(sw_l) and C[t] < sw_l:
            brk_dn, sw_l = t, np.nan
        if t >= 2 and np.isfinite(atr[t - 1]):
            disp = abs(C[t - 1] - O[t - 1]) >= disp_mult * atr[t - 1]
            if disp and L[t] > H[t - 2] and 0 <= t - brk_up <= max_after:
                out[t] = 1
            elif disp and H[t] < L[t - 2] and 0 <= t - brk_dn <= max_after:
                out[t] = -1
    return out


# ── Order blocks (LuxAlgo) ────────────────────────────────────────────────────
def order_blocks(df: pd.DataFrame, length: int = 5, max_keep: int = 50):
    """Order Block Detector [LuxAlgo] : pivot de volume (length/length) ; os = 1 (marché « bas ») si
    low[length] < plus bas des length dernières barres, 0 si high[length] > plus haut.
    OB haussier (os = 1) : [low[length], hl2[length]], mitigé quand le plus bas des length barres passe sous son bas.
    OB baissier (os = 0) : [hl2[length], high[length]], mitigé quand le plus haut passe au-dessus.
    Retourne le niveau moyen (avg) du dernier OB actif de chaque sens."""
    H, L, C, V = (df[c].to_numpy(float) for c in ("High", "Low", "Close", "Volume"))
    n = len(df)
    upper = pd.Series(H).rolling(length).max().to_numpy()
    lower = pd.Series(L).rolling(length).min().to_numpy()
    phv, _ = _pivots(V, V, length, length)
    bull_avg = np.full(n, np.nan)
    bear_avg = np.full(n, np.nan)
    bulls, bears = [], []
    os_ = 0
    for t in range(n):
        if t >= length and np.isfinite(upper[t]):
            if H[t - length] > upper[t]:
                os_ = 0
            elif L[t - length] < lower[t]:
                os_ = 1
            if not np.isnan(phv[t]):
                hl2 = (H[t - length] + L[t - length]) / 2
                if os_ == 1:
                    bulls.append((L[t - length], hl2))
                else:
                    bears.append((hl2, H[t - length]))
            bulls = [z for z in bulls if not lower[t] < z[0]][-max_keep:]
            bears = [z for z in bears if not upper[t] > z[1]][-max_keep:]
        if bulls:
            bull_avg[t] = (bulls[-1][0] + bulls[-1][1]) / 2
        if bears:
            bear_avg[t] = (bears[-1][0] + bears[-1][1]) / 2
    return bull_avg, bear_avg


# ── Sessions (heure de New York) ──────────────────────────────────────────────
def session_levels(df: pd.DataFrame, bar_td: pd.Timedelta):
    """Plus haut / plus bas de la dernière session ASIA (20:00-00:00) et LNDN (02:00-05:00) TERMINÉE,
    et sweep : mèche au-delà d'un de ces niveaux puis clôture revenue en deçà (−1 sweep du haut, +1 du bas)."""
    H, L, C = (df[c].to_numpy(float) for c in ("High", "Low", "Close"))
    open_ny = (df.index - bar_td).tz_convert("America/New_York")
    mins = open_ny.hour * 60 + open_ny.minute
    sess = {"asia": (20 * 60, 24 * 60), "lndn": (2 * 60, 5 * 60)}
    n = len(df)
    res = {}
    sweep = np.zeros(n)
    for name, (a, b) in sess.items():
        inside = (mins >= a) & (mins < b)
        cur_hi = cur_lo = np.nan
        done_hi = np.full(n, np.nan)
        done_lo = np.full(n, np.nan)
        last_hi = last_lo = np.nan
        prev_in = False
        for t in range(n):
            if inside[t]:
                if not prev_in:
                    cur_hi, cur_lo = H[t], L[t]
                else:
                    cur_hi, cur_lo = max(cur_hi, H[t]), min(cur_lo, L[t])
            elif prev_in:                       # la session vient de se terminer
                last_hi, last_lo = cur_hi, cur_lo
            if not inside[t]:
                done_hi[t], done_lo[t] = last_hi, last_lo
                if np.isfinite(last_hi) and H[t] > last_hi and C[t] < last_hi:
                    sweep[t] = -1
                elif np.isfinite(last_lo) and L[t] < last_lo and C[t] > last_lo:
                    sweep[t] = 1
            prev_in = inside[t]
        res[name] = (done_hi, done_lo)
    return res, sweep


# ── MSS après sweep + displacement, turtle soup ──────────────────────────────
def mss(df: pd.DataFrame, atr: np.ndarray, k: int = 3, disp_mult: float = 1.5):
    """mss_sweep_killzone : clôture au-delà du dernier swing (k/k) non cassé.  Tendance = sens de la dernière cassure.
    Signal fort (±1) = inversion de tendance (MSS) + le swing opposé a balayé le précédent + displacement."""
    O, H, L, C = (df[c].to_numpy(float) for c in ("Open", "High", "Low", "Close"))
    ph, pl = _pivots(H, L, k, k)
    n = len(df)
    trend_out = np.zeros(n)
    sig = np.zeros(n)
    sh = sh_prev = sl = sl_prev = np.nan
    sh_broken = sl_broken = False
    trend = 0
    for t in range(n):
        if not np.isnan(ph[t]):
            sh_prev, sh, sh_broken = sh, ph[t], False
        if not np.isnan(pl[t]):
            sl_prev, sl, sl_broken = sl, pl[t], False
        disp = np.isfinite(atr[t]) and abs(C[t] - O[t]) >= disp_mult * atr[t]
        if not np.isnan(sh) and not sh_broken and C[t] > sh and not np.isnan(sl):
            if trend != 1 and not np.isnan(sl_prev) and sl < sl_prev and disp:
                sig[t] = 1
            sh_broken, trend = True, 1
        elif not np.isnan(sl) and not sl_broken and C[t] < sl and not np.isnan(sh):
            if trend != -1 and not np.isnan(sh_prev) and sh > sh_prev and disp:
                sig[t] = -1
            sl_broken, trend = True, -1
        trend_out[t] = trend
    return trend_out, sig


def turtle_soup(df: pd.DataFrame, lookback: int = 5):
    """Turtle soup : la barre dépasse un des `lookback` derniers pivots 1/1 puis clôture de l'autre côté
    (−1 au-dessus d'un sommet, +1 sous un creux).  Sans la confirmation CHoCH optionnelle du script."""
    H, L, C = (df[c].to_numpy(float) for c in ("High", "Low", "Close"))
    ph, pl = _pivots(H, L, 1, 1)
    n = len(df)
    out = np.zeros(n)
    highs, lows = [], []
    for t in range(n):
        for lv in highs:
            if H[t] > lv and C[t] < lv:
                out[t] = -1
                break
        if out[t] == 0:
            for lv in lows:
                if L[t] < lv and C[t] > lv:
                    out[t] = 1
                    break
        highs = [lv for lv in highs if C[t] <= lv]       # un pivot cassé en clôture n'est plus une liquidité
        lows = [lv for lv in lows if C[t] >= lv]
        if not np.isnan(ph[t]):
            highs = (highs + [ph[t]])[-lookback:]
        if not np.isnan(pl[t]):
            lows = (lows + [pl[t]])[-lookback:]
    return out


# ── RSI ───────────────────────────────────────────────────────────────────────
def _rsi(close: pd.Series, n: int = 14) -> pd.Series:
    d = close.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    return 100 - 100 / (1 + up / dn.replace(0, np.nan))


def rsi_divergence(H, L, rsi, left=5, right=2, min_dist=4, max_dist=60, ob=70, os_=30, min_diff=1.0):
    """rsi_div_fvg_sim : deux pivots de prix (left/right) ; baissière = plus haut plus haut avec RSI plus bas
    (au moins un des deux RSI ≥ ob) ; haussière = l'inverse.  Signal à la confirmation du 2e pivot."""
    ph, pl = _pivots(H, L, left, right)
    n = len(H)
    out = np.zeros(n)
    last_h = last_l = None      # (barre du pivot, prix, rsi)
    for t in range(n):
        p = t - right
        if not np.isnan(ph[t]) and np.isfinite(rsi[p]):
            cur = (p, ph[t], rsi[p])
            if last_h and min_dist <= p - last_h[0] <= max_dist and cur[1] > last_h[1] \
                    and cur[2] < last_h[2] - min_diff and max(cur[2], last_h[2]) >= ob:
                out[t] = -1
            last_h = cur
        if not np.isnan(pl[t]) and np.isfinite(rsi[p]):
            cur = (p, pl[t], rsi[p])
            if last_l and min_dist <= p - last_l[0] <= max_dist and cur[1] < last_l[1] \
                    and cur[2] > last_l[2] + min_diff and min(cur[2], last_l[2]) <= os_:
                out[t] = 1
            last_l = cur
    return out


# ── VWAP de séance ────────────────────────────────────────────────────────────
def session_vwap(df: pd.DataFrame, bar_td: pd.Timedelta):
    """VWAP ancré à 18:00 New York (début de séance des CFD / futures), écart-type pondéré par le volume.
    Volume = volume de ticks Dukascopy ; barre sans volume → poids 1."""
    open_ny = (df.index - bar_td).tz_convert("America/New_York")
    day = (open_ny - pd.Timedelta(hours=18)).normalize()
    tp = ((df["High"] + df["Low"] + df["Close"]) / 3).to_numpy()
    v = df["Volume"].to_numpy(float)
    v = np.where(v > 0, v, 1.0)
    g = pd.Series(day.asi8, index=df.index)
    cv = pd.Series(v).groupby(g.to_numpy()).cumsum().to_numpy()
    cpv = pd.Series(tp * v).groupby(g.to_numpy()).cumsum().to_numpy()
    cp2v = pd.Series(tp * tp * v).groupby(g.to_numpy()).cumsum().to_numpy()
    vwap = cpv / cv
    sd = np.sqrt(np.maximum(cp2v / cv - vwap ** 2, 0))
    return vwap, sd


# ── Second entry (Al Brooks H1/H2 – L1/L2) ───────────────────────────────────
def second_entry(df: pd.DataFrame, ema_len: int = 20):
    """Biais = clôture vs EMA 20.  En biais haussier, une barre de pullback a un plus haut plus bas que la
    précédente ; la barre suivante qui dépasse le plus haut précédent compte une jambe (H1 = 1re, H2 = 2e).
    Le comptage repart à zéro sur un nouveau plus haut de swing ou quand le biais change.  Inverse en baissier.
    Valeur : +1 (H1), +2 (H2), −1 (L1), −2 (L2) sur la barre du signal, 0 sinon."""
    H, L, C = (df[c].to_numpy(float) for c in ("High", "Low", "Close"))
    ema = df["Close"].ewm(span=ema_len, adjust=False, min_periods=ema_len).mean().to_numpy()
    n = len(df)
    out = np.zeros(n)
    bias = 0
    cnt = 0
    in_pb = False
    ext = np.nan
    for t in range(1, n):
        b = 0 if np.isnan(ema[t]) else (1 if C[t] > ema[t] else -1)
        if b != bias:
            bias, cnt, in_pb, ext = b, 0, False, (H[t] if b == 1 else L[t])
            continue
        if bias == 1:
            if H[t] > ext and not in_pb:
                ext, cnt = H[t], 0                 # nouveau plus haut : tendance, pas de pullback
            elif H[t] < H[t - 1]:
                in_pb = True
            elif in_pb and H[t] > H[t - 1]:
                cnt += 1
                in_pb = False
                out[t] = min(cnt, 2)
                if H[t] > ext:
                    ext, cnt = H[t], 0
        elif bias == -1:
            if L[t] < ext and not in_pb:
                ext, cnt = L[t], 0
            elif L[t] > L[t - 1]:
                in_pb = True
            elif in_pb and L[t] < L[t - 1]:
                cnt += 1
                in_pb = False
                out[t] = -min(cnt, 2)
                if L[t] < ext:
                    ext, cnt = L[t], 0
    return out


# ── Assemblage ───────────────────────────────────────────────────────────────
# Groupes activables séparément (config.pine_groups) pour mesurer l'apport de chaque famille.
PINE_GROUPS = {
    "fvg": ["fvg_bull_dist", "fvg_bear_dist", "fvg_h4_bull_dist", "fvg_h4_bear_dist", "fvg_d_bull_dist",
            "fvg_d_bear_dist", "ifvg_recent", "bag_recent"],
    "ob": ["ob_bull_dist", "ob_bear_dist", "ob_h4_bull_dist", "ob_h4_bear_dist"],
    "session": ["asia_hi_dist", "asia_lo_dist", "lndn_hi_dist", "lndn_lo_dist", "sweep_recent"],
    "structure": ["mss_trend", "mss_recent", "tsoup_recent"],
    "turtle": ["donch20_pos", "donch55_pos", "donch_break", "nr7", "nr7_break"],
    "rsi": ["rsi_cross_recent", "rsi_ma_diff", "rsi_div_recent"],
    "vwap": ["vwap_z", "vwap_slope", "rel_volume"],
    "price_action": ["second_entry", "prev_bar_pos", "shock_z"],
}

PINE_COLS = [
    "fvg_bull_dist", "fvg_bear_dist", "fvg_h4_bull_dist", "fvg_h4_bear_dist", "fvg_d_bull_dist", "fvg_d_bear_dist",
    "ifvg_recent", "bag_recent",
    "ob_bull_dist", "ob_bear_dist", "ob_h4_bull_dist", "ob_h4_bear_dist",
    "asia_hi_dist", "asia_lo_dist", "lndn_hi_dist", "lndn_lo_dist", "sweep_recent",
    "mss_trend", "mss_recent", "tsoup_recent",
    "donch20_pos", "donch55_pos", "donch_break", "nr7", "nr7_break",
    "shock_z", "rsi_cross_recent", "rsi_ma_diff", "rsi_div_recent",
    "vwap_z", "vwap_slope", "rel_volume", "second_entry", "prev_bar_pos",
]


def add_pine_features(out: pd.DataFrame, atr: pd.Series, groups=None) -> Tuple[pd.DataFrame, List[str]]:
    """Ajoute les colonnes de PINE_COLS à ``out`` (barres de décision, index = heure de clôture).
    ``groups`` : noms de PINE_GROUPS à mettre dans l'observation (None = tous).  Toutes les colonnes sont
    calculées ; seules celles des groupes choisis sont renvoyées comme features."""
    df = out[["Open", "High", "Low", "Close", "Volume"]].astype(float)
    H, L, C = (df[c].to_numpy() for c in ("High", "Low", "Close"))
    a = atr.replace(0, np.nan).to_numpy()
    bar_td = pd.Timedelta(pd.Series(df.index).diff().median())

    # FVG du timeframe de décision + iFVG + breakaway gap
    bt, bb, ifvg = fvg_levels(df)
    out["fvg_bull_dist"] = _dist(bt, C, a)
    out["fvg_bear_dist"] = _dist(bb, C, a)
    out["ifvg_recent"] = _recent(ifvg)
    out["bag_recent"] = _recent(breakaway_gap(df, a))

    # FVG H4 et journaliers : niveaux connus à la clôture de la bougie HTF, distance au prix actuel
    for tag, rule in (("h4", "4h"), ("d", "1D")):
        if bar_td >= pd.Timedelta(rule):
            out[f"fvg_{tag}_bull_dist"] = DMAX
            out[f"fvg_{tag}_bear_dist"] = DMAX
            continue
        hb = _resample(df, rule)
        t_, b_, _ = fvg_levels(hb)
        lv = _to_decision(pd.DataFrame({"t": t_, "b": b_}, index=hb.index), df.index, np.nan)
        out[f"fvg_{tag}_bull_dist"] = _dist(np.where(lv["t"] <= C, lv["t"], np.nan), C, a)
        out[f"fvg_{tag}_bear_dist"] = _dist(np.where(lv["b"] >= C, lv["b"], np.nan), C, a)

    # Order blocks LuxAlgo, timeframe de décision et H4
    ba, be = order_blocks(df)
    out["ob_bull_dist"] = _dist(ba, C, a)
    out["ob_bear_dist"] = _dist(be, C, a)
    if bar_td < pd.Timedelta("4h"):
        hb = _resample(df, "4h")
        ha, he = order_blocks(hb)
        lv = _to_decision(pd.DataFrame({"a": ha, "e": he}, index=hb.index), df.index, np.nan)
        out["ob_h4_bull_dist"] = _dist(lv["a"].to_numpy(), C, a)
        out["ob_h4_bear_dist"] = _dist(lv["e"].to_numpy(), C, a)
    else:
        out["ob_h4_bull_dist"] = DMAX
        out["ob_h4_bear_dist"] = DMAX

    # Niveaux de session et sweeps
    lv, sw = session_levels(df, bar_td)
    out["asia_hi_dist"] = _dist(lv["asia"][0], C, a)
    out["asia_lo_dist"] = _dist(lv["asia"][1], C, a)
    out["lndn_hi_dist"] = _dist(lv["lndn"][0], C, a)
    out["lndn_lo_dist"] = _dist(lv["lndn"][1], C, a)
    out["sweep_recent"] = _recent(sw)

    # Structure : MSS après sweep + displacement, turtle soup
    tr, sig = mss(df, a)
    out["mss_trend"] = tr
    out["mss_recent"] = _recent(sig)
    out["tsoup_recent"] = _recent(turtle_soup(df))

    # Turtle (Donchian 20 / 55, cassure du canal précédent) et NR7
    for n_ in (20, 55):
        hh = df["High"].rolling(n_).max().to_numpy()
        ll = df["Low"].rolling(n_).min().to_numpy()
        rng = hh - ll
        out[f"donch{n_}_pos"] = np.where(rng > 0, (C - ll) / np.where(rng > 0, rng, 1), 0.5)
    prev20h = df["High"].rolling(20).max().shift(1).to_numpy()
    prev20l = df["Low"].rolling(20).min().shift(1).to_numpy()
    out["donch_break"] = np.where(H > prev20h, 1.0, np.where(L < prev20l, -1.0, 0.0))
    rng = (df["High"] - df["Low"]).to_numpy()
    prev_min = pd.Series(rng).rolling(6).min().shift(1).to_numpy()
    nr = (rng > 0) & (rng < prev_min)
    out["nr7"] = nr.astype(float)
    nr_h = pd.Series(np.where(nr, H, np.nan)).shift(1).to_numpy()
    nr_l = pd.Series(np.where(nr, L, np.nan)).shift(1).to_numpy()
    out["nr7_break"] = np.where(H > nr_h, 1.0, np.where(L < nr_l, -1.0, 0.0))     # cassure de la barre NR7 précédente

    # Choc de capitulation : rendement / écart-type des rendements des 120 barres précédentes
    ret = np.log(df["Close"]).diff()
    vol = ret.rolling(120, min_periods=60).std().shift(1)
    out["shock_z"] = np.clip((ret / vol).fillna(0).to_numpy(), -10, 10)

    # RSI de séance et divergences
    rsi = _rsi(df["Close"])
    r = rsi.to_numpy()
    rp = rsi.shift(1).to_numpy()
    cross = np.where((rp < 30) & (r >= 30), 1.0, np.where((rp > 70) & (r <= 70), -1.0, 0.0))
    out["rsi_cross_recent"] = _recent(cross)
    out["rsi_ma_diff"] = ((rsi - rsi.rolling(9).mean()) / 10).fillna(0).clip(-5, 5).to_numpy()
    out["rsi_div_recent"] = _recent(rsi_divergence(H, L, r), k=5)

    # VWAP de séance et volume relatif
    vw, sd = session_vwap(df, bar_td)
    out["vwap_z"] = np.clip(np.where(sd > 0, (C - vw) / np.where(sd > 0, sd, 1), 0), -5, 5)
    out["vwap_slope"] = np.clip(pd.Series(vw).diff(6).to_numpy() / a, -5, 5)
    v = df["Volume"]
    out["rel_volume"] = np.clip((v / v.rolling(20).mean().shift(1)).replace([np.inf, -np.inf], np.nan).fillna(1).to_numpy(), 0, 10)

    # Second entry et position dans la bougie précédente
    out["second_entry"] = second_entry(df)
    ph_, pl_ = np.roll(H, 1), np.roll(L, 1)
    pr = ph_ - pl_
    pos = np.where(pr > 0, (C - pl_) / np.where(pr > 0, pr, 1), 0.5)
    pos[0] = 0.5
    out["prev_bar_pos"] = np.clip(pos, -2, 3)

    for c in PINE_COLS:
        out[c] = pd.to_numeric(out[c], errors="coerce").fillna(0.0)
    if groups is None:
        return out, list(PINE_COLS)
    unknown = set(groups) - set(PINE_GROUPS)
    if unknown:
        raise ValueError(f"Groupes Pine inconnus : {sorted(unknown)} (connus : {sorted(PINE_GROUPS)})")
    return out, [c for g in PINE_GROUPS if g in groups for c in PINE_GROUPS[g]]

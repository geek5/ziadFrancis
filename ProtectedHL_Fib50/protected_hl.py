"""Port Python de l'indicateur Pine « Protected Highs & Lows ».

Même machine à états que le script : swings par pivots, tendance, protected low (haussier) /
protected high (baissier) posé sur une clôture au-delà du dernier swing, inversé sur une clôture
à travers, et qui se décale (ratchet) quand le prix clôture au-delà d'un nouveau swing de référence.
La bougie du swing ne compte que si le M1 montre que son extrême s'est formé après l'extrême opposé.

Chaque appel à ``f_nDrawLevel`` du Pine devient un événement (une ligne de ``events``).
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def pivots(high: np.ndarray, low: np.ndarray, left: int, right: int):
    """ta.pivothigh / ta.pivotlow : valeur connue à la bougie p + right (NaN sinon).

    Pivot haut : plus haut strictement supérieur aux `left` bougies de gauche et ≥ aux `right` de droite.
    """
    n = len(high)
    ph = np.full(n, np.nan)
    pl = np.full(n, np.nan)
    for p in range(left, n - right):
        h, l = high[p], low[p]
        if h > high[p - left:p].max() and h >= high[p + 1:p + right + 1].max():
            ph[p + right] = h
        if l < low[p - left:p].min() and l <= low[p + 1:p + right + 1].min():
            pl[p + right] = l
    return ph, pl


def _extreme_since(arr, bar, from_bar, cap, incl_start, want_max):
    """f_highestSinceCapped / f_lowestSinceCapped : extrême sur (from_bar, bar] ou [from_bar, bar].

    À égalité, la bougie la plus récente gagne (la boucle Pine part de la bougie courante
    et ne remplace que sur > / <)."""
    full = bar - from_bar
    n = max(0, min(full, cap))
    last = n - 1 if (not incl_start and n == full and n > 0) else n
    seg = arr[bar - last: bar + 1][::-1]          # du plus récent au plus ancien
    k = int(np.argmax(seg) if want_max else np.argmin(seg))
    return float(seg[k]), bar - k


def run_indicator(bars: pd.DataFrame, left: int = 5, right: int = 5, lookback: int = 1500):
    """Exécute l'indicateur bougie par bougie (à la clôture).

    Retourne ``(state, events)`` :
    - ``state`` : par bougie, trend (+1/−1/0), prot_hi, prot_lo et leurs bougies d'origine ;
    - ``events`` : chaque niveau tracé (kind PH/PL, prix, bougie du niveau, bougie de l'événement,
      cause : init / flip / ratchet).
    """
    high, low, close = (bars[c].to_numpy(float) for c in ("High", "Low", "Close"))
    hi_after_lo = bars["hi_after_lo"].to_numpy(bool)
    lo_after_hi = bars["lo_after_hi"].to_numpy(bool)
    sw_hi, sw_lo = pivots(high, low, left, right)
    n = len(bars)

    incl_hi = lambda b, fb: bool(hi_after_lo[b - max(0, min(b - fb, 1999))])
    incl_lo = lambda b, fb: bool(lo_after_hi[b - max(0, min(b - fb, 1999))])
    hs = lambda b, fb: _extreme_since(high, b, fb, lookback, incl_hi(b, fb), True)
    ls = lambda b, fb: _extreme_since(low, b, fb, lookback, incl_lo(b, fb), False)

    trend = 0
    prot_hi = prot_lo = np.nan
    prot_hi_bar = prot_lo_bar = -1
    last_hi = last_lo = np.nan
    last_hi_bar = last_lo_bar = -1
    ref_px, ref_bar, upd_bar = np.nan, -1, None
    events = []
    st = np.zeros((n, 5))

    def draw(b, level_bar, price, is_ph, cause):
        events.append(dict(event_bar=b, level_bar=level_bar, price=price,
                           kind="PH" if is_ph else "PL", cause=cause))

    for b in range(n):
        piv_bar = b - right
        if not np.isnan(sw_hi[b]):
            last_hi, last_hi_bar = sw_hi[b], piv_bar
        if not np.isnan(sw_lo[b]):
            last_lo, last_lo_bar = sw_lo[b], piv_bar

        if trend == 0 and not np.isnan(last_hi) and not np.isnan(last_lo):
            if close[b] > last_hi:
                trend = 1
                prot_lo, prot_lo_bar = ls(b, last_hi_bar)
                draw(b, prot_lo_bar, prot_lo, False, "init")
                upd_bar = b
            elif close[b] < last_lo:
                trend = -1
                prot_hi, prot_hi_bar = hs(b, last_lo_bar)
                draw(b, prot_hi_bar, prot_hi, True, "init")
                upd_bar = b

        # nPivBar >= nUpdBar est faux en Pine quand nUpdBar est na.
        if trend == -1 and not np.isnan(sw_lo[b]) and upd_bar is not None and piv_bar >= upd_bar:
            if np.isnan(ref_px) or sw_lo[b] < ref_px:
                ref_px, ref_bar = sw_lo[b], piv_bar
        if trend == 1 and not np.isnan(sw_hi[b]) and upd_bar is not None and piv_bar >= upd_bar:
            if np.isnan(ref_px) or sw_hi[b] > ref_px:
                ref_px, ref_bar = sw_hi[b], piv_bar

        if trend == -1:
            if not np.isnan(prot_hi) and close[b] > prot_hi:
                trend = 1
                prot_lo, prot_lo_bar = ls(b, prot_hi_bar)
                draw(b, prot_lo_bar, prot_lo, False, "flip")
                prot_hi, ref_px, upd_bar = np.nan, np.nan, b
            elif not np.isnan(ref_px) and close[b] < ref_px:
                prot_hi, prot_hi_bar = hs(b, ref_bar)
                draw(b, prot_hi_bar, prot_hi, True, "ratchet")
                ref_px, upd_bar = np.nan, b
        elif trend == 1:
            if not np.isnan(prot_lo) and close[b] < prot_lo:
                trend = -1
                prot_hi, prot_hi_bar = hs(b, prot_lo_bar)
                draw(b, prot_hi_bar, prot_hi, True, "flip")
                prot_lo, ref_px, upd_bar = np.nan, np.nan, b
            elif not np.isnan(ref_px) and close[b] > ref_px:
                prot_lo, prot_lo_bar = ls(b, ref_bar)
                draw(b, prot_lo_bar, prot_lo, False, "ratchet")
                ref_px, upd_bar = np.nan, b

        st[b] = (trend, prot_hi, prot_lo, prot_hi_bar, prot_lo_bar)

    state = pd.DataFrame(st, index=bars.index,
                         columns=["trend", "prot_hi", "prot_lo", "prot_hi_bar", "prot_lo_bar"])
    ev = pd.DataFrame(events, columns=["event_bar", "level_bar", "price", "kind", "cause"])
    if len(ev):
        ev["event_time"] = bars.index[ev["event_bar"]]
        ev["level_time"] = bars.index[ev["level_bar"]]
    return state, ev

"""Ordres limite à 50 % de la jambe après chaque protected low / high, simulés sur le M1.

Règles (décidées à la clôture des bougies du timeframe, exécutées sur le M1 de la bougie suivante) :
- Nouveau PL (création, inversion ou décalage) → setup ACHAT : jambe = du PL au plus haut atteint
  depuis la bougie du PL.  Ordre limite à ``entry_fib`` de la jambe (50 % par défaut),
  SL au PL (− marge), TP = entrée + ``tp_r`` × risque.  Symétrique pour un PH → VENTE.
- Tant que l'ordre n'est pas touché, chaque nouveau plus haut (clôture de bougie) agrandit la jambe :
  l'entrée et le TP se décalent, le SL reste au PL.
- Un nouveau PL/PH remplace l'ordre en attente (décalage → nouvelle jambe, inversion → sens opposé).
- Une seule position à la fois ; les événements arrivés pendant une position sont ignorés.
- Exécution : l'ordre est touché quand le M1 traverse l'entrée (à l'ouverture si gap).  Sur la bougie
  M1 de l'exécution, seul le SL est vérifié (pessimiste) ; ensuite SL avant TP si les deux sont touchés.

Variante ``entry_mode="market"`` : pas d'ordre limite, on entre au marché dès la confirmation du PL/PH,
à l'ouverture du premier M1 de la bougie suivante.  Même SL (PL/PH − marge) ; TP = entrée ± ``tp_r`` × risque
calculé sur le prix d'exécution.  Pas de jambe ni de déplacement.
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def _levels(d, anchor, extreme, sl, fib, tp_r):
    entry = extreme - d * fib * abs(extreme - anchor)
    risk = (entry - sl) * d
    return entry, entry + d * tp_r * risk, risk


def run_strategy(bars: pd.DataFrame, m1: pd.DataFrame, bar_id: np.ndarray, events: pd.DataFrame,
                 tp_r: float = 1.5, entry_fib: float = 0.5, entry_mode: str = "fib",
                 sl_buffer_atr: float = 0.0, sl_mode: str = "level",
                 max_pending_bars=None, min_risk_atr: float = 0.0,
                 spread_bps: float = 1.0, slippage_bps: float = 0.1):
    """Retourne ``(trades, setups, moves)``.

    trades : une ligne par position (R brut et net de coûts) ;
    setups : chaque ordre posé et son sort (filled / replaced / expired / skipped / open) ;
    moves  : historique des prix de l'ordre (création + chaque déplacement) pour les graphiques.

    entry_mode : "fib" (ordre limite à ``entry_fib`` de la jambe) ou "market" (entrée directe).
    """
    if entry_mode not in ("fib", "market"):
        raise ValueError(f"entry_mode inconnu : {entry_mode!r}")
    market = entry_mode == "market"
    if sl_mode not in ("level", "confirm_candle"):
        raise ValueError(f"sl_mode inconnu : {sl_mode!r} (attendu 'level' ou 'confirm_candle')")
    H, L, C = (bars[c].to_numpy(float) for c in ("High", "Low", "Close"))
    atr = bars["atr"].to_numpy(float)
    times = bars.index
    mo, mh, ml, mc = (m1[c].to_numpy(float) for c in ("Open", "High", "Low", "Close"))
    mt = m1.index
    starts = np.searchsorted(bar_id, np.arange(len(bars) + 1))
    ev_by_bar = {b: g for b, g in events.groupby("event_bar")} if len(events) else {}
    cost_frac = (spread_bps + 2 * slippage_bps) / 1e4

    trades, setups, moves = [], [], []
    setup = None          # ordre en attente
    pos = None            # position ouverte

    def close_pos(price, t, reason):
        nonlocal pos
        p = pos
        gross = (price - p["entry"]) * p["dir"]
        trades.append({**{k: p[k] for k in ("setup_id", "dir", "anchor", "anchor_time", "extreme",
                                            "extreme_time", "entry", "sl", "tp", "risk", "n_moves",
                                            "created_time", "fill_time")},
                       "exit_time": t, "exit_price": price, "exit_reason": reason,
                       "r_gross": gross / p["risk"],
                       "r_net": (gross - p["entry"] * cost_frac) / p["risk"]})
        pos = None

    def end_setup(status, t):
        nonlocal setup
        setups[setup["row"]].update(status=status, end_time=t)
        setup = None

    for b in range(len(bars)):
        # ── 1. Exécution sur le M1 de la bougie b ───────────────────────────────
        for i in range(starts[b], starts[b + 1]):
            if setup is not None and pos is None:
                d, e = setup["dir"], setup["entry"]
                touched = market or (ml[i] <= e if d == 1 else mh[i] >= e)
                if touched:
                    if market:
                        fill = mo[i]
                    else:
                        fill = min(mo[i], e) if d == 1 else max(mo[i], e)
                    if (fill - setup["sl"]) * d <= 0:          # ouverture déjà au-delà du SL
                        end_setup("skipped", mt[i])
                        continue
                    pos = {**setup, "entry": fill, "fill_time": mt[i],
                           "risk": (fill - setup["sl"]) * d}
                    pos["tp"] = fill + d * tp_r * pos["risk"]
                    end_setup("filled", mt[i])
                    if (ml[i] <= pos["sl"]) if d == 1 else (mh[i] >= pos["sl"]):
                        close_pos(pos["sl"], mt[i], "SL")
                    continue
            if pos is not None:
                d, sl, tp = pos["dir"], pos["sl"], pos["tp"]
                if d == 1:
                    if mo[i] <= sl: close_pos(mo[i], mt[i], "SL_gap"); continue
                    if mo[i] >= tp: close_pos(mo[i], mt[i], "TP_gap"); continue
                    if ml[i] <= sl: close_pos(sl, mt[i], "SL"); continue
                    if mh[i] >= tp: close_pos(tp, mt[i], "TP"); continue
                else:
                    if mo[i] >= sl: close_pos(mo[i], mt[i], "SL_gap"); continue
                    if mo[i] <= tp: close_pos(mo[i], mt[i], "TP_gap"); continue
                    if mh[i] >= sl: close_pos(sl, mt[i], "SL"); continue
                    if ml[i] <= tp: close_pos(tp, mt[i], "TP"); continue

        # ── 2. Clôture de la bougie b : la jambe s'agrandit ? ───────────────────
        if setup is not None and not market:
            d = setup["dir"]
            new_ext = H[b] if d == 1 else L[b]
            if (new_ext - setup["extreme"]) * d > 0:
                setup["extreme"], setup["extreme_time"] = new_ext, times[b]
                setup["entry"], setup["tp"], setup["risk"] = _levels(
                    d, setup["anchor"], new_ext, setup["sl"], entry_fib, tp_r)
                setup["n_moves"] += 1
                moves.append(dict(setup_id=setup["setup_id"], time=times[b], entry=setup["entry"],
                                  extreme=new_ext, tp=setup["tp"]))
            if max_pending_bars is not None and b - setup["bar"] >= max_pending_bars:
                end_setup("expired", times[b])

        # ── 3. Nouveau PL / PH → nouvel ordre ───────────────────────────────────
        if b in ev_by_bar and pos is None:
            ev = ev_by_bar[b].iloc[-1]
            # Événement filtré (colonne optionnelle « tradable ») : il annule l'ordre en attente,
            # comme tout nouveau PL/PH, mais n'en pose pas de nouveau.
            if "tradable" in ev.index and not bool(ev["tradable"]):
                if setup is not None:
                    end_setup("replaced", times[b])
                continue
            d = 1 if ev["kind"] == "PL" else -1
            lb = int(ev["level_bar"])
            seg = H[lb:b + 1] if d == 1 else L[lb:b + 1]
            k = int(np.argmax(seg) if d == 1 else np.argmin(seg))
            extreme, ext_bar = float(seg[k]), lb + k
            anchor = float(ev["price"])
            # SL au niveau protégé, ou à l'extrême de la bougie qui a confirmé le PL/PH
            # (plus bas de la bougie b pour un achat, plus haut pour une vente).
            sl_ref = anchor if sl_mode == "level" else (L[b] if d == 1 else H[b])
            sl = sl_ref - d * sl_buffer_atr * atr[b]
            if market:   # prix indicatif = clôture ; l'exécution réelle se fait à l'ouverture suivante
                entry = C[b]
                risk = (entry - sl) * d
                tp = entry + d * tp_r * risk
            else:
                entry, tp, risk = _levels(d, anchor, extreme, sl, entry_fib, tp_r)
            if setup is not None:
                end_setup("replaced", times[b])
            sid = len(setups)
            row = dict(setup_id=sid, dir=d, kind=ev["kind"], cause=ev["cause"], created_time=times[b],
                       anchor=anchor, anchor_time=times[lb], extreme0=extreme, entry0=entry,
                       status="open", end_time=pd.NaT)
            setups.append(row)
            if risk <= 0 or risk < min_risk_atr * atr[b]:
                setups[sid].update(status="skipped", end_time=times[b])
                continue
            setup = dict(setup_id=sid, row=sid, dir=d, bar=b, anchor=anchor, anchor_time=times[lb],
                         extreme=extreme, extreme_time=times[ext_bar], entry=entry, sl=sl, tp=tp,
                         risk=risk, n_moves=0, created_time=times[b])
            moves.append(dict(setup_id=sid, time=times[b], entry=entry, extreme=extreme, tp=tp))

    if pos is not None:
        close_pos(mc[-1], mt[-1], "end_of_data")
    return pd.DataFrame(trades), pd.DataFrame(setups), pd.DataFrame(moves)


def summarize(trades: pd.DataFrame, col: str = "r_net") -> pd.Series:
    """Statistiques en R (1 trade = 1R de risque)."""
    if trades.empty:
        return pd.Series({"n_trades": 0})
    r = trades[col]
    eq = r.cumsum()
    win, loss = r[r > 0].sum(), -r[r < 0].sum()
    return pd.Series({
        "n_trades": len(r),
        "win_rate_%": 100 * (r > 0).mean(),
        "avg_R": r.mean(),
        "total_R": r.sum(),
        "profit_factor": win / loss if loss > 0 else np.inf,
        "max_drawdown_R": (eq - eq.cummax()).min(),
        "longs": int((trades["dir"] == 1).sum()),
        "shorts": int((trades["dir"] == -1).sum()),
        "avg_moves": trades["n_moves"].mean(),
    })

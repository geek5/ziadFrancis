from __future__ import annotations

import numpy as np
import pandas as pd


def drawdown(equity: pd.Series) -> pd.Series:
    """Drawdown relatif à chaque instant par rapport au plus haut historique de l'equity."""
    peak = equity.cummax()
    return equity / peak - 1.0


def summarize_equity(equity_df: pd.DataFrame, initial_equity: float = 10_000.0,
                     periods_per_year: int = 252 * 24 * 12) -> dict:
    """
    Résume la courbe d'equity (rendement, drawdown, Sharpe, Sortino, Calmar).

    periods_per_year pour des barres M5 : 252 jours * 24h * 12 barres/h ≈ 72 576.
    L'XAUUSD se négocie ~23h/jour sur des semaines de 5 jours ; la valeur par défaut est une borne haute prudente.
    """
    if equity_df.empty:
        return {}
    eq = equity_df["equity"].astype(float)
    n = len(eq)
    returns = eq.pct_change().replace([np.inf, -np.inf], np.nan).dropna()
    total_return = eq.iloc[-1] / initial_equity - 1.0
    max_dd = drawdown(eq).min()

    # Rendement annualisé (mise à l'échelle de type CAGR selon le nombre de barres).
    ann_return = (1.0 + total_return) ** (periods_per_year / max(n, 1)) - 1.0

    # Sharpe (rendement excédentaire avec un taux sans risque supposé nul, à l'échelle de la barre).
    sharpe = np.nan
    ret_std = returns.std()
    if ret_std and ret_std > 0:
        sharpe = returns.mean() / ret_std * np.sqrt(periods_per_year)

    # Sortino : ne pénalise que la volatilité à la baisse.
    sortino = np.nan
    down = returns[returns < 0]
    if len(down) > 1:
        down_std = down.std()
        if down_std > 0:
            sortino = returns.mean() / down_std * np.sqrt(periods_per_year)

    # Calmar : rendement annualisé divisé par la valeur absolue du drawdown maximal.
    calmar = np.nan
    if np.isfinite(ann_return) and abs(max_dd) > 1e-10:
        calmar = ann_return / abs(max_dd)

    return {
        "initial_equity": initial_equity,
        "final_equity": float(eq.iloc[-1]),
        "total_return_pct": float(total_return * 100),
        "annualized_return_pct": float(ann_return * 100) if np.isfinite(ann_return) else np.nan,
        "max_drawdown_pct": float(max_dd * 100),
        "sharpe_like": float(sharpe) if np.isfinite(sharpe) else np.nan,
        "sortino_ratio": float(sortino) if np.isfinite(sortino) else np.nan,
        "calmar_ratio": float(calmar) if np.isfinite(calmar) else np.nan,
        "n_equity_points": int(n),
    }


def summarize_trades(trades: pd.DataFrame) -> dict:
    """Statistiques sur les trades : nombre, taux de gain, profit factor, R moyen/médian, durée moyenne."""
    if trades is None or trades.empty:
        return {
            "n_trades": 0,
            "win_rate_pct": np.nan,
            "profit_factor": np.nan,
            "avg_r": np.nan,
            "median_r": np.nan,
            "avg_bars_in_trade": np.nan,
        }
    # Profit factor = profits bruts / pertes brutes (infini s'il n'y a aucune perte)
    pnl = trades["pnl"].astype(float)
    gross_profit = pnl[pnl > 0].sum()
    gross_loss = -pnl[pnl < 0].sum()
    pf = gross_profit / gross_loss if gross_loss > 0 else np.inf
    return {
        "n_trades": int(len(trades)),
        "win_rate_pct": float((pnl > 0).mean() * 100),
        "profit_factor": float(pf),
        "avg_r": float(trades["r_mult"].mean()),
        "median_r": float(trades["r_mult"].median()),
        "avg_bars_in_trade": float(trades["bars_in_trade"].mean()),
    }


def full_report(equity_df: pd.DataFrame, trades: pd.DataFrame,
                initial_equity: float = 10_000.0,
                periods_per_year: int = 252 * 24 * 12) -> pd.DataFrame:
    """Rapport complet : métriques d'equity et de trades regroupées dans un seul DataFrame."""
    d = {}
    d.update(summarize_equity(equity_df, initial_equity=initial_equity,
                              periods_per_year=periods_per_year))
    d.update(summarize_trades(trades))
    return pd.DataFrame.from_dict(d, orient="index", columns=["value"])

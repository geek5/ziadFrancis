"""Global configuration for the trading platform backend.

All paths are resolved relative to the repository root so the backend can be
started from anywhere.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]

DATA_DIR = Path(os.environ.get("TP_DATA_DIR", ROOT_DIR / "data"))
PARQUET_DIR = Path(os.environ.get("TP_PARQUET_DIR", DATA_DIR / "parquet"))
RESULTS_DIR = Path(os.environ.get("TP_RESULTS_DIR", ROOT_DIR / "results"))
CACHE_DIR = Path(os.environ.get("TP_CACHE_DIR", ROOT_DIR / ".cache"))
CONFIG_DB = Path(os.environ.get("TP_CONFIG_DB", ROOT_DIR / "results" / "platform.sqlite"))

# Source timezone of the raw CSV files (as produced by the data vendor).
# Verified: MNQ/ES/NQ 15s daily files start at 17:00 and end at 15:59:45,
# which matches the CME session break 16:00-17:00 *Chicago* time.
DEFAULT_SOURCE_TZ = os.environ.get("TP_SOURCE_TZ", "America/Chicago")
# All session logic (Asia, London, NY AM, ...) is expressed in New York time.
SESSION_TZ = "America/New_York"
# Timestamps are always stored as UTC epoch seconds in the storage layer.


@dataclass(frozen=True)
class InstrumentSpec:
    """Contract specification used by the execution engine."""

    symbol: str
    name: str
    tick_size: float
    tick_value: float          # $ per tick per contract
    point_value: float         # $ per point per contract
    fee_per_contract: float    # round turn commission (both sides combined)
    slippage_ticks: float = 0.5
    spread_ticks: float = 0.5
    venue: str = "CME"
    asset_class: str = "futures"


FUTURES_SPECS: dict[str, InstrumentSpec] = {
    "MNQ": InstrumentSpec("MNQ", "Micro E-mini Nasdaq-100", 0.25, 0.5, 2.0, 1.2),
    "NQ": InstrumentSpec("NQ", "E-mini Nasdaq-100", 0.25, 5.0, 20.0, 2.4),
    "MES": InstrumentSpec("MES", "Micro E-mini S&P 500", 0.25, 1.25, 5.0, 1.2),
    "ES": InstrumentSpec("ES", "E-mini S&P 500", 0.25, 12.5, 50.0, 2.4),
    "RTY": InstrumentSpec("RTY", "E-mini Russell 2000", 0.10, 5.0, 50.0, 2.4),
    "M2K": InstrumentSpec("M2K", "Micro E-mini Russell 2000", 0.10, 0.5, 5.0, 1.2),
    "YM": InstrumentSpec("YM", "E-mini Dow", 1.0, 5.0, 5.0, 2.4),
    "MYM": InstrumentSpec("MYM", "Micro E-mini Dow", 1.0, 0.5, 0.5, 1.2),
    "CL": InstrumentSpec("CL", "Crude Oil", 0.01, 10.0, 1000.0, 2.4),
    "MCL": InstrumentSpec("MCL", "Micro Crude Oil", 0.01, 1.0, 100.0, 1.2),
    "GC": InstrumentSpec("GC", "Gold", 0.10, 10.0, 100.0, 2.4),
    "MGC": InstrumentSpec("MGC", "Micro Gold", 0.10, 1.0, 10.0, 1.2),
    "6E": InstrumentSpec("6E", "Euro FX", 0.00005, 6.25, 125000.0, 2.4),
    "ZB": InstrumentSpec("ZB", "30Y T-Bond", 1 / 32, 31.25, 1000.0, 2.4),
    "ZN": InstrumentSpec("ZN", "10Y T-Note", 1 / 64, 15.625, 1000.0, 2.4),
}

CRYPTO_SPECS: dict[str, InstrumentSpec] = {
    "BTC/USDT": InstrumentSpec("BTC/USDT", "Bitcoin / USDT", 0.01, 0.01, 1.0, 0.0, 0.0, 0.0, "binance", "crypto"),
    "ETH/USDT": InstrumentSpec("ETH/USDT", "Ether / USDT", 0.01, 0.01, 1.0, 0.0, 0.0, 0.0, "binance", "crypto"),
}


def get_spec(symbol: str) -> InstrumentSpec:
    """Return the contract spec for a symbol, guessing sane defaults otherwise."""
    key = symbol.upper()
    if key in FUTURES_SPECS:
        return FUTURES_SPECS[key]
    if symbol in CRYPTO_SPECS:
        return CRYPTO_SPECS[symbol]
    if key in CRYPTO_SPECS:
        return CRYPTO_SPECS[key]
    return InstrumentSpec(symbol, symbol, 0.01, 0.01, 1.0, 0.0)


def ensure_dirs() -> None:
    for p in (PARQUET_DIR, RESULTS_DIR, CACHE_DIR, CONFIG_DB.parent):
        p.mkdir(parents=True, exist_ok=True)

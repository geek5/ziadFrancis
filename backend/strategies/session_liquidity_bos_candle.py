"""Session Liquidity + BOS, single contract on the confirmation candle.

Identical to ``session_liquidity_choch_candle`` (configuration C, frozen on 3
years of MNQ 1m) except for **one** thing: the confirmation signal is a **BOS**
(break of structure, continuation) instead of a **CHoCH** (change of character).
Everything else — sessions, sweep, bias, protected level, limit at the extreme
of the confirmation candle, take profit on the opposite extreme, structural
stop, one trade per New York day — is inherited unchanged.
"""
from __future__ import annotations

from .session_liquidity_choch_candle import SessionLiquidityChochCandle


class SessionLiquidityBosCandle(SessionLiquidityChochCandle):
    id = "session_liquidity_bos_candle"
    name = "Session Liquidity + BOS (bougie de confirmation)"
    version = "1.0.0"
    description = ("Same as the reference configuration C but the entry is "
                   "confirmed by a BOS instead of a CHoCH: one limit at the "
                   "extreme of the confirmation candle, TP on the opposite "
                   "extreme, structural stop.")

    # Configuration C gelée, avec `signal = bos`
    PARAMS = {
        **SessionLiquidityChochCandle.PARAMS,
        "signal": {"default": "bos", "type": "select",
                   "label": "Confirmation signal",
                   "options": [["choch", "CHoCH"], ["bos", "BOS"]]},
        "swing_length": {"default": 2, "type": "number", "label": "Structure length",
                         "min": 2, "max": 50, "step": 1},
        "sl_buffer_ticks": {"default": 0, "type": "number",
                            "label": "Stop buffer (ticks)", "min": 0, "max": 200,
                            "step": 1},
        "max_trades_per_day": {"default": 1, "type": "number",
                               "label": "Max trades per New York day (0 = all)",
                               "min": 0, "max": 10, "step": 1},
        "session_closes": {"default": ["09:30", "09:45", "10:00"],
                           "type": "multiselect", "label": "Session closes (NY)",
                           "options": SessionLiquidityChochCandle.PARAMS["session_closes"]["options"]},
    }

"""Session Liquidity + CHoCH (bougie de confirmation) — biais conservé.

Variante de la configuration C (``session_liquidity_choch_candle``) : le biais
n'est **plus remis à NEUTRE** à la clôture d'une session. Il n'est remplacé que
lorsque le **high ou le low d'une session est pris** (sweep) : c'est ce niveau-là
qui décide du nouveau biais. Tout le reste (sweep → CHoCH dans le sens du biais,
limite au low/high de la bougie de confirmation, stop sous le niveau protégé,
objectif sur l'extrême opposé de la bougie, 1 trade par jour) est inchangé.
"""
from __future__ import annotations

from .session_liquidity_choch_candle import SessionLiquidityChochCandle


class SessionLiquidityChochCandleHold(SessionLiquidityChochCandle):
    id = "session_liquidity_choch_candle_hold"
    name = "Session Liquidity + CHoCH (bougie de confirmation, biais conservé)"
    version = "1.0.0"
    description = ("Configuration C mais le biais n'est pas effacé à la clôture "
                   "des sessions : il ne change qu'au toucher du high ou du low "
                   "d'une session.")

    PARAMS = {
        **SessionLiquidityChochCandle.PARAMS,
        "bias_hold": {"default": True, "type": "bool",
                      "label": "Keep the bias across session closes"},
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

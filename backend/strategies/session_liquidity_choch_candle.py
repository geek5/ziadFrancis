"""Session Liquidity + CHoCH, single contract on the confirmation candle.

The candidate that survived the significance screen: one limit at the extreme of
the CHoCH confirmation candle (low for a long, high for a short) and the take
profit on the opposite extreme of that same candle — the "contrat 1" of
``session_liquidity_choch_two_tp``, alone, with the structural stop.

Everything else is inherited unchanged: sessions / sweep / bias / CHoCH
(optional HH-LL sequence), daily reset, no entry before 09:30 New York, blocks
after a stop or a take profit.
"""
from __future__ import annotations

from ..core.types import Bar
from ..core.visuals import rgba
from .base import BEAR, BULL, StrategyContext
from .session_liquidity_choch import BEAR_COLOR, BULL_COLOR
from .session_liquidity_choch_two_tp import SessionLiquidityChochTwoTp


class SessionLiquidityChochCandle(SessionLiquidityChochTwoTp):
    id = "session_liquidity_choch_candle"
    name = "Session Liquidity + CHoCH (bougie de confirmation)"
    version = "1.1.0"
    description = ("One limit at the extreme of the confirmation candle, take "
                   "profit on the opposite extreme of the candle, structural stop. "
                   "Defaults frozen on configuration C (validated on 3 years).")

    # Configuration C, gelée après l'optimisation : 5 bougies de swing, 2 ticks
    # de marge sous le niveau protégé, pas d'exigence de séquence HH/LL, les
    # cinq clôtures de session (09:30, 09:45, 09:55, 10:00, 11:00).
    PARAMS = {
        **SessionLiquidityChochTwoTp.PARAMS,
        "sl_buffer_ticks": {"default": 0, "type": "number",
                            "label": "Stop buffer (ticks)", "min": 0, "max": 200,
                            "step": 1},
        "require_sequence": {"default": False, "type": "bool",
                             "label": "Require the HH/LL sequence before the CHoCH"},
    }

    def _enter(self, bar: Bar, ctx: StrategyContext, bias: str, sweep: dict,
               rec: dict, direction: str) -> None:
        spec = ctx.engine.spec
        buffer = float(self.params["sl_buffer_ticks"]) * spec.tick_size
        ref = rec.get("stopReference")
        if ref is None:
            ctx.ignore("no protected level", bias=bias)
            return
        if direction == BULL:
            stop, entry, tp = float(ref) - buffer, bar.l, bar.h
            valid = stop < entry < tp
        else:
            stop, entry, tp = float(ref) + buffer, bar.h, bar.l
            valid = stop > entry > tp
        if not valid:
            ctx.ignore("limit levels inconsistent with the structure", bias=bias)
            return

        meta = {
            "session": sweep["session"], "bias": bias, "leg": "c1",
            "liquidityLevels": [{"session": sweep["session"], "side": sweep["side"],
                                 "level": sweep["level"], "sweptAt": sweep["time"]}],
            "sweepTime": sweep["time"], "chochTime": rec["time"],
            "structureLevel": rec.get("level"), "protectedLevel": ref,
            "entryLevel": entry,
            "entryReason": (f"{bias} bias — {sweep['session']} {sweep['side']} "
                            f"{sweep['level']:.2f} swept, {self.signal_label} {direction}, "
                            f"limit @ {entry:.2f} → candle extreme {tp:.2f}"),
        }
        if direction == BULL:
            ctx.buy_limit(entry, 1.0, stop_loss=stop, take_profit=tp,
                          reason="slc_candle", tag="c1", meta=meta)
        else:
            ctx.sell_limit(entry, 1.0, stop_loss=stop, take_profit=tp,
                           reason="slc_candle", tag="c1", meta=meta)

        ctx.set("placed", int(ctx.get("placed", 0)) + 1)
        ctx.note("limit placed", leg="c1", direction=direction, price=entry,
                 stop=stop, take_profit=tp, session=sweep["session"], bias=bias)
        ctx.set("entries", int(ctx.get("entries", 0)) + 1)
        ctx.set("pending", {"direction": direction, "stop": stop, "ref": ref,
                            "cycle": (ctx.get("cycle") or {}).get("key")})
        ctx.set("phase", "ENTRY_PENDING")
        self._draw(bar, ctx, direction, entry, tp, stop)

    def _draw(self, bar: Bar, ctx: StrategyContext, direction: str, entry: float,
              tp: float, stop: float) -> None:
        colour = BULL_COLOR if direction == BULL else BEAR_COLOR
        t = bar.t
        ctx.annotate("marker", f"slc:confirm:{t}", startTime=t, endTime=t, availableAt=t,
                     price=bar.l if direction == BULL else bar.h,
                     position="belowBar" if direction == BULL else "aboveBar",
                     shape="arrowUp" if direction == BULL else "arrowDown",
                     text=self.signal_label, style={"color": colour})
        ctx.annotate("verticalLine", f"slc:confirmline:{t}", startTime=t, time=t,
                     availableAt=t, style={"color": rgba(colour, 0.5), "lineWidth": 1,
                                           "lineStyle": 2})
        for wid, price, text, style in (
            ("entry", entry, "Entry", {"color": colour, "lineWidth": 2, "lineStyle": 0}),
            ("sl", stop, "SL", {"color": BEAR_COLOR if direction == BULL else BULL_COLOR,
                                "lineWidth": 1, "lineStyle": 2}),
            ("tp", tp, "TP", {"color": "#7c8798", "lineWidth": 1, "lineStyle": 2}),
        ):
            ctx.annotate("horizontalLine", f"slc:{wid}:{t}", startTime=t, endTime=None,
                         availableAt=t, price=float(price), extendRight=True,
                         status="active", label=text, style=style)

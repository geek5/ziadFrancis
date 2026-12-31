"""Session Liquidity + CHoCH, two contracts with two targets.

Same rules as the dual variant (sessions, sweep, bias, CHoCH, structural stop,
daily reset, no entry before 09:30 New York) but the entry is the one of the
previous backtest: **one limit at the extreme of the confirmation candle**, for
**two contracts**:

* **contract 1** — take profit exactly as before: the high (long) / low (short)
  of the confirmation candle;
* **contract 2** — take profit at ``risk_reward`` (2 by default) from its own
  fill, the shared structural stop being the risk.

The two contracts are independent positions: each one exits at its own target
or at the common stop.
"""
from __future__ import annotations

from ..core.types import Bar
from ..core.visuals import rgba
from .base import BEAR, BULL, StrategyContext
from .session_liquidity_choch import (
    BEAR_COLOR,
    BULL_COLOR,
)
from .session_liquidity_choch_dual import SessionLiquidityChochDual


class SessionLiquidityChochTwoTp(SessionLiquidityChochDual):
    id = "session_liquidity_choch_two_tp"
    name = "Session Liquidity + CHoCH (2 contrats, TP1 + RR 2)"
    version = "1.0.0"
    description = ("One limit at the extreme of the confirmation candle for two "
                   "contracts: contract 1 targets the candle high/low, contract 2 "
                   "targets risk_reward (2R) from its fill, same structural stop.")

    # ── entry: 2 contracts at the same limit, two targets ────────────────
    def _enter(self, bar: Bar, ctx: StrategyContext, bias: str, sweep: dict,
               rec: dict, direction: str) -> None:
        spec = ctx.engine.spec
        buffer = float(self.params["sl_buffer_ticks"]) * spec.tick_size
        ref = rec.get("stopReference")            # swing LL (bull) / HH (bear)
        if ref is None:
            ctx.ignore("no protected level", bias=bias)
            return

        rr = float(self.params.get("risk_reward") or 2.0)
        if direction == BULL:
            stop = float(ref) - buffer
            entry = bar.l
            tp1 = bar.h
            tp2 = entry + rr * (entry - stop)
            valid = stop < entry < tp1 and tp2 > entry
        else:
            stop = float(ref) + buffer
            entry = bar.h
            tp1 = bar.l
            tp2 = entry - rr * (stop - entry)
            valid = stop > entry > tp1 and tp2 < entry
        if not valid:
            ctx.ignore("limit levels inconsistent with the structure", bias=bias)
            return

        common = {
            "session": sweep["session"],
            "bias": bias,
            "liquidityLevels": [{"session": sweep["session"], "side": sweep["side"],
                                 "level": sweep["level"], "sweptAt": sweep["time"]}],
            "sweepTime": sweep["time"],
            "chochTime": rec["time"],
            "structureLevel": rec.get("level"),
            "protectedLevel": ref,
        }

        # contract 1 → the candle extreme, exactly like the previous backtest
        meta1 = {
            **common, "leg": "c1", "entryLevel": entry, "target": "candle extreme",
            "entryReason": (f"{bias} bias — {sweep['session']} {sweep['side']} "
                            f"{sweep['level']:.2f} swept, CHoCH {direction}, "
                            f"contract 1 @ {entry:.2f} → candle extreme"),
        }
        # contract 2 → the engine derives the target from the fill (meta.rr)
        meta2 = {
            **common, "leg": "c2", "entryLevel": entry, "target": f"{rr:g}R", "rr": rr,
            "entryReason": (f"{bias} bias — {sweep['session']} {sweep['side']} "
                            f"{sweep['level']:.2f} swept, CHoCH {direction}, "
                            f"contract 2 @ {entry:.2f} → {rr:g}R"),
        }
        if direction == BULL:
            ctx.buy_limit(entry, 1.0, stop_loss=stop, take_profit=tp1,
                          reason="slc_two_c1", tag="c1", meta=meta1)
            ctx.buy_limit(entry, 1.0, stop_loss=stop, take_profit=None,
                          reason="slc_two_c2", tag="c2", meta=meta2)
        else:
            ctx.sell_limit(entry, 1.0, stop_loss=stop, take_profit=tp1,
                           reason="slc_two_c1", tag="c1", meta=meta1)
            ctx.sell_limit(entry, 1.0, stop_loss=stop, take_profit=None,
                           reason="slc_two_c2", tag="c2", meta=meta2)

        ctx.set("placed", int(ctx.get("placed", 0)) + 2)
        ctx.note("limit placed", leg="c1/c2", direction=direction, price=entry,
                 stop=stop, take_profit=tp1, rr=rr, session=sweep["session"], bias=bias)

        ctx.set("entries", int(ctx.get("entries", 0)) + 1)
        ctx.set("pending", {"direction": direction, "stop": stop, "ref": ref,
                            "cycle": (ctx.get("cycle") or {}).get("key")})
        ctx.set("phase", "ENTRY_PENDING")
        ctx.set("dual", {"entry1": entry, "entry2": entry, "tp1": tp1, "tp2": tp2,
                         "stop": stop, "time": bar.t, "direction": direction})
        self._draw_two(ctx, bar, direction, entry, tp1, tp2, stop)

    # ── viewer annotations ───────────────────────────────────────────────
    def _draw_two(self, ctx: StrategyContext, bar: Bar, direction: str, entry: float,
                  tp1: float, tp2: float, stop: float) -> None:
        colour = BULL_COLOR if direction == BULL else BEAR_COLOR
        t = bar.t
        ctx.annotate("marker", f"slc:confirm:{t}", startTime=t, endTime=t,
                     availableAt=t, price=bar.l if direction == BULL else bar.h,
                     position="belowBar" if direction == BULL else "aboveBar",
                     shape="arrowUp" if direction == BULL else "arrowDown",
                     text="CHoCH", style={"color": colour})
        ctx.annotate("verticalLine", f"slc:confirmline:{t}", startTime=t, time=t,
                     availableAt=t, style={"color": rgba(colour, 0.5), "lineWidth": 1,
                                           "lineStyle": 2})
        for wid, price, text, style in (
            ("entry", entry, "Entry ×2", {"color": colour, "lineWidth": 2, "lineStyle": 0}),
            ("sl", stop, "SL", {"color": BEAR_COLOR if direction == BULL else BULL_COLOR,
                                "lineWidth": 1, "lineStyle": 2}),
            ("tp1", tp1, "TP1", {"color": "#7c8798", "lineWidth": 1, "lineStyle": 2}),
            ("tp2", tp2, "TP2 (RR)", {"color": "#7c8798", "lineWidth": 1, "lineStyle": 0}),
        ):
            ctx.annotate("horizontalLine", f"slc:{wid}:{t}", startTime=t, endTime=None,
                         availableAt=t, price=float(price), extendRight=True,
                         status="active", label=text, style=style)

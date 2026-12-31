"""Session Liquidity + CHoCH, dual limit entries (leg1 / leg2).

Everything that decides *when* a setup exists is unchanged (session closes,
sweep, bias, CHoCH validation — the HH/LL sequence of ``..._seq``, which can be
turned off with ``require_sequence``).  Only the **entry** and the **take
profit** change:

Bullish (after the sweep of a session low and a confirmed bullish CHoCH, on the
confirmation candle)::

    Entry 1 = Low of the confirmation candle          (buy limit)
    Entry 2 = (High of the candle + Swing Lower Low) / 2   (buy limit)
    TP1     = High of the confirmation candle
    TP2     = Entry 2 + (Entry 2 − Stop)        (1:1 from Entry 2)
    Stop    = protected level − buffer          (structural, shared)

Bearish is the mirror::

    Entry 1 = High of the confirmation candle,  Entry 2 = (Low + Swing Higher High)/2
    TP1     = Low of the confirmation candle,   TP2 = Entry 2 − (Stop − Entry 2)

Both limits are placed on the confirmation candle and can only fill from the
next candle onwards (no retroactive execution).  They are two independent
positions (``leg1`` / ``leg2``), each with its own stop and target; a limit that
price never revisits is never filled.  The bias keeps updating while a leg is
open, and the leg is only closed by its stop or its target.

After a stop the remaining limit of the cycle is cancelled and a sweep of
another session is needed; after a take profit nothing is taken before the next
New York day.
"""
from __future__ import annotations

from ..core.tz import NY, parse_hhmm
from ..core.types import Bar
from ..core.visuals import rgba
from .base import BEAR, BULL, StrategyContext
from .session_liquidity_choch import (
    BEARISH,
    BULLISH,
    NEUTRAL,
    ENTRY_OPEN_MIN,
    BULL_COLOR,
    BEAR_COLOR,
)
from .session_liquidity_choch_seq import SessionLiquidityChochSequence


class SessionLiquidityChochDual(SessionLiquidityChochSequence):
    id = "session_liquidity_choch_dual"
    name = "Session Liquidity + CHoCH (dual limit)"
    version = "1.0.0"
    description = ("Same sessions / sweep / bias / CHoCH rules; two limit entries "
                   "(candle extreme and 50 % of the swing), TP1 on the candle and "
                   "TP2 at 1:1 from Entry 2, shared structural stop.")

    PARAMS = {
        **SessionLiquidityChochSequence.PARAMS,
        "require_sequence": {"default": True, "type": "bool",
                             "label": "Require the HH/LL sequence before the CHoCH"},
    }

    # ── lifecycle ────────────────────────────────────────────────────────
    def initialize(self, context: StrategyContext) -> None:
        super().initialize(context)
        # the two limits are two independent legs
        if context.engine is not None:
            context.engine.cfg.max_open_positions = max(
                2, int(context.engine.cfg.max_open_positions or 1))
        context.set("placed", 0)          # limit orders sent
        context.set("filled", 0)          # limit orders filled

    def _sequence_ok(self, ctx: StrategyContext, direction: str) -> bool:
        if not self.params.get("require_sequence", True):
            return True
        return super()._sequence_ok(ctx, direction)

    # ── entry: two limit orders ──────────────────────────────────────────
    def _enter(self, bar: Bar, ctx: StrategyContext, bias: str, sweep: dict,
               rec: dict, direction: str) -> None:
        spec = ctx.engine.spec
        buffer = float(self.params["sl_buffer_ticks"]) * spec.tick_size
        ref = rec.get("stopReference")            # swing LL (bull) / HH (bear)
        if ref is None:
            ctx.ignore("no protected level", bias=bias)
            return

        if direction == BULL:
            stop = float(ref) - buffer
            entry1, entry2 = bar.l, (bar.h + float(ref)) / 2.0
            tp1, tp2 = bar.h, entry2 + (entry2 - stop)
            valid = stop < entry2 < entry1 <= bar.h and tp1 > entry1 and tp2 > entry2
        else:
            stop = float(ref) + buffer
            entry1, entry2 = bar.h, (bar.l + float(ref)) / 2.0
            tp1, tp2 = bar.l, entry2 - (stop - entry2)
            valid = stop > entry2 > entry1 >= bar.l and tp1 < entry1 and tp2 < entry2
        if not valid:
            ctx.ignore("limit levels inconsistent with the structure", bias=bias)
            ctx.note("dual entry rejected: inconsistent levels", bias=bias,
                     stop=stop, entry1=entry1, entry2=entry2, tp1=tp1, tp2=tp2)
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
        legs = (
            ("leg1", entry1, tp1, "candle extreme"),
            ("leg2", entry2, tp2, "50% of the swing"),
        )
        for leg, entry, tp, label in legs:
            meta = {
                **common,
                "leg": leg,
                "entryLevel": entry,
                "entryReason": (f"{bias} bias — {sweep['session']} {sweep['side']} "
                                f"{sweep['level']:.2f} swept, CHoCH {direction}, "
                                f"{leg} limit @ {entry:.2f} ({label})"),
            }
            if direction == BULL:
                ctx.buy_limit(entry, 1.0, stop_loss=stop, take_profit=tp,
                              reason=f"slc_dual_{leg}", tag=leg, meta=meta)
            else:
                ctx.sell_limit(entry, 1.0, stop_loss=stop, take_profit=tp,
                               reason=f"slc_dual_{leg}", tag=leg, meta=meta)
            ctx.set("placed", int(ctx.get("placed", 0)) + 1)
            ctx.note("limit placed", leg=leg, direction=direction, price=entry,
                     stop=stop, take_profit=tp, session=sweep["session"], bias=bias)

        ctx.set("entries", int(ctx.get("entries", 0)) + 1)
        ctx.set("pending", {"direction": direction, "stop": stop, "ref": ref,
                            "cycle": (ctx.get("cycle") or {}).get("key")})
        ctx.set("phase", "ENTRY_PENDING")
        ctx.set("dual", {"entry1": entry1, "entry2": entry2, "tp1": tp1, "tp2": tp2,
                         "stop": stop, "time": bar.t, "direction": direction})
        self._draw_setup(ctx, bar, direction, entry1, entry2, tp1, tp2, stop)

    # ── viewer annotations ───────────────────────────────────────────────
    def _draw_setup(self, ctx: StrategyContext, bar: Bar, direction: str,
                    entry1: float, entry2: float, tp1: float, tp2: float,
                    stop: float) -> None:
        colour = BULL_COLOR if direction == BULL else BEAR_COLOR
        t = bar.t
        # the confirmation candle
        ctx.annotate("marker", f"slc:confirm:{t}", startTime=t, endTime=t,
                     availableAt=t, price=bar.l if direction == BULL else bar.h,
                     position="belowBar" if direction == BULL else "aboveBar",
                     shape="arrowUp" if direction == BULL else "arrowDown",
                     text="CHoCH", style={"color": colour})
        ctx.annotate("verticalLine", f"slc:confirmline:{t}", startTime=t, time=t,
                     availableAt=t, style={"color": rgba(colour, 0.5), "lineWidth": 1,
                                           "lineStyle": 2})
        for wid, price, text, style in (
            ("e1", entry1, "Entry 1", {"color": colour, "lineWidth": 2, "lineStyle": 0}),
            ("e2", entry2, "Entry 2", {"color": colour, "lineWidth": 2, "lineStyle": 2}),
            ("sl", stop, "SL", {"color": BEAR_COLOR if direction == BULL else BULL_COLOR,
                                "lineWidth": 1, "lineStyle": 2}),
            ("tp1", tp1, "TP1", {"color": "#7c8798", "lineWidth": 1, "lineStyle": 2}),
            ("tp2", tp2, "TP2", {"color": "#7c8798", "lineWidth": 1, "lineStyle": 0}),
        ):
            ctx.annotate("horizontalLine", f"slc:{wid}:{t}", startTime=t,
                         endTime=None, availableAt=t, price=float(price),
                         extendRight=True, status="active", label=text, style=style)

    # ── execution callbacks ──────────────────────────────────────────────
    def on_order_filled(self, order, ctx: StrategyContext) -> None:
        leg = order.get("tag") if isinstance(order, dict) else ""
        ctx.set("filled", int(ctx.get("filled", 0)) + 1)
        ctx.note("leg filled", leg=leg, price=order.get("price") if isinstance(order, dict) else None,
                 time=order.get("time") if isinstance(order, dict) else ctx.now)
        super().on_order_filled(order, ctx)

    def on_trade_closed(self, trade, ctx: StrategyContext) -> None:
        # the legs are independent: the sibling limit stays live until the
        # session close cancels it (see _roll_cycle) or it gets filled.
        # Only the *new setups* are blocked (parent: stop → next session,
        # take profit → next day).
        super().on_trade_closed(trade, ctx)

    # ── a session close cancels the pending limits ───────────────────────
    def _roll_cycle(self, bar: Bar, ctx: StrategyContext) -> None:
        before = (ctx.get("cycle") or {}).get("key")
        super()._roll_cycle(bar, ctx)
        after = (ctx.get("cycle") or {}).get("key")
        if after and after != before and ctx.engine.pending:
            ctx.cancel_all()
            ctx.note("pending limits cancelled by the session close")

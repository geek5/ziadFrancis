"""Session Liquidity + CHoCH — entry on the CHoCH, stop moved on every BOS.

Same session / sweep / bias / CHoCH rules as the frozen configuration C
(5 bougies de swing, cinq clôtures de session, pas de séquence HH/LL, pas
d'entrée avant 09:30 New York, reset quotidien).  Two changes:

* **entry on the CHoCH**: a market order is sent on the confirmation candle and
  filled at the open of the next candle (no more limit at the candle extreme);
* **trailing structural stop**: the stop starts on the protected level of the
  CHoCH and is **moved on every BOS** in the direction of the position — the
  new stop is the swing the BOS created (the protected level returned by the
  structure indicator), never moved against the position;
* target: ``risk_reward`` × the initial risk (2R by default), as before.
"""
from __future__ import annotations

from ..core.types import Bar
from ..core.visuals import rgba
from .base import BEAR, BULL, StrategyContext
from .session_liquidity_choch import BEAR_COLOR, BULL_COLOR
from .session_liquidity_choch_candle import SessionLiquidityChochCandle


class SessionLiquidityChochTrail(SessionLiquidityChochCandle):
    id = "session_liquidity_choch_trail"
    name = "Session Liquidity + CHoCH (SL suiveur sur chaque BOS)"
    version = "1.0.0"
    description = ("Entry at the CHoCH confirmation, stop on the protected swing "
                   "and moved to the new swing produced by every BOS in the "
                   "direction of the position.")

    # ── lifecycle ────────────────────────────────────────────────────────
    def initialize(self, context: StrategyContext) -> None:
        super().initialize(context)
        context.set("trail_bos", None)

    # ── main loop ────────────────────────────────────────────────────────
    def on_bar(self, bar: Bar, ctx: StrategyContext) -> None:
        super().on_bar(bar, ctx)
        self._trail_stop(bar, ctx)

    # ── entry: market on the CHoCH confirmation ──────────────────────────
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
            risk = bar.c - stop
        else:
            stop = float(ref) + buffer
            risk = stop - bar.c
        if risk <= 0:
            ctx.ignore("invalid stop distance", bias=bias)
            return

        meta = {
            "session": sweep["session"], "bias": bias, "leg": "c1", "rr": rr,
            "liquidityLevels": [{"session": sweep["session"], "side": sweep["side"],
                                 "level": sweep["level"], "sweptAt": sweep["time"]}],
            "sweepTime": sweep["time"], "chochTime": rec["time"],
            "structureLevel": rec.get("level"), "protectedLevel": ref,
            "entryReason": (f"{bias} bias — {sweep['session']} {sweep['side']} "
                            f"{sweep['level']:.2f} swept, CHoCH {direction} @ market "
                            f"{bar.c:.2f}, stop {stop:.2f} (trailed on each BOS)"),
        }
        if direction == BULL:
            ctx.buy(1.0, stop_loss=stop, reason="slc_trail", tag=direction, meta=meta)
        else:
            ctx.sell(1.0, stop_loss=stop, reason="slc_trail", tag=direction, meta=meta)

        ctx.set("entries", int(ctx.get("entries", 0)) + 1)
        ctx.set("pending", {"direction": direction, "stop": stop, "ref": ref,
                            "cycle": (ctx.get("cycle") or {}).get("key")})
        ctx.set("phase", "ENTRY_PENDING")
        ctx.set("trail_bos", None)
        ctx.note("entry on CHoCH", bias=bias, direction=direction, price=bar.c,
                 stop=stop, rr=rr, session=sweep["session"])
        self._draw_setup_choch(bar, ctx, direction, stop, rr, risk)

    # ── the stop follows the swing of every BOS ──────────────────────────
    def _trail_stop(self, bar: Bar, ctx: StrategyContext) -> None:
        pos = ctx.position
        if pos is None:
            return
        structure = ctx.indicator("structure")
        rec = structure.last_bos
        if not rec or rec.get("time") == ctx.get("trail_bos"):
            return
        want = BULL if pos.direction == "long" else BEAR
        if rec.get("direction") != want:
            return
        if rec.get("time", 0) <= pos.entry_time:
            return                                # a BOS from before the entry
        level = rec.get("stopReference")          # the swing the BOS created
        if level is None:
            return
        ctx.set("trail_bos", rec.get("time"))
        buffer = float(self.params["sl_buffer_ticks"]) * ctx.engine.spec.tick_size
        if pos.direction == "long":
            cand = float(level) - buffer
            if pos.stop_loss is not None and cand <= pos.stop_loss:
                return
        else:
            cand = float(level) + buffer
            if pos.stop_loss is not None and cand >= pos.stop_loss:
                return
        ctx.modify_stops(stop_loss=cand)
        ctx.note("stop moved on BOS", level=cand, bosLevel=rec.get("level"),
                 bosTime=rec.get("time"), direction=pos.direction)

    # ── viewer annotations for the market entry ──────────────────────────
    def _draw_setup_choch(self, bar: Bar, ctx: StrategyContext, direction: str,
                          stop: float, rr: float, risk: float) -> None:
        colour = BULL_COLOR if direction == BULL else BEAR_COLOR
        t = bar.t
        ctx.annotate("marker", f"slc:confirm:{t}", startTime=t, endTime=t, availableAt=t,
                     price=bar.l if direction == BULL else bar.h,
                     position="belowBar" if direction == BULL else "aboveBar",
                     shape="arrowUp" if direction == BULL else "arrowDown",
                     text="CHoCH", style={"color": colour})
        ctx.annotate("verticalLine", f"slc:confirmline:{t}", startTime=t, time=t,
                     availableAt=t, style={"color": rgba(colour, 0.5), "lineWidth": 1,
                                           "lineStyle": 2})
        tp = bar.c + rr * risk if direction == BULL else bar.c - rr * risk
        for wid, price, text, style in (
            ("entry", bar.c, "Entry", {"color": colour, "lineWidth": 2, "lineStyle": 0}),
            ("sl", stop, "SL", {"color": BEAR_COLOR if direction == BULL else BULL_COLOR,
                                "lineWidth": 1, "lineStyle": 2}),
            ("tp", tp, f"TP {rr:g}R", {"color": "#7c8798", "lineWidth": 1, "lineStyle": 2}),
        ):
            ctx.annotate("horizontalLine", f"slc:{wid}:{t}", startTime=t, endTime=None,
                         availableAt=t, price=float(price), extendRight=True,
                         status="active", label=text, style=style)

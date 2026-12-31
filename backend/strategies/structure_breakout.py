"""Structure BOS / CHoCH — trades the breaks of the reference structure script.

The strategy reads the *Market Structure* indicator (same rules as the Pine
script "Structure BOS / CHoCH"): it never computes structure on its own, it only
reacts to the events the indicator already published on the closed bar.

Signals
-------
**CHoCH** (change of character) — the leg flips: the entry goes in the
direction of the flip.  **BOS** (break of structure) — the trend continues: the
entry goes in the direction of the break.  ``signal`` chooses which ones to
trade (``choch``, ``bos`` or ``both``).

Entry, stop, target
-------------------
* entry — market order on the close of the signal bar, filled by the engine at
  the open of the next candle;
* stop — the **protected level** the break created (the origin of the new leg:
  lowest low for a long, highest high for a short) plus ``sl_buffer_ticks``;
* target — ``risk_reward`` times the risk measured from the close.

Nothing is taken while a position is open, after ``entry_cutoff`` (NY time) and
everything is closed at ``force_close``.
"""
from __future__ import annotations

from ..core.tz import NY, parse_hhmm
from ..core.types import Bar
from .base import BEAR, BULL, BaseStrategy, StrategyContext


class StructureBreakout(BaseStrategy):
    id = "structure_breakout"
    name = "Structure BOS / CHoCH"
    version = "1.0.0"
    description = ("Takes the CHoCH (reversal) and/or BOS (continuation) of the "
                   "Structure BOS / CHoCH indicator, stop on the protected level.")

    INDICATORS = {
        "structure": {"id": "market_structure", "params": {"swing_length": 5}},
        "atr": {"id": "atr", "params": {"period": 14}},
    }

    PARAMS = {
        "signal": {"default": "choch", "type": "select", "label": "Signal traded",
                   "options": [["choch", "CHoCH only"], ["bos", "BOS only"],
                               ["both", "CHoCH and BOS"]]},
        "swing_length": {"default": 5, "type": "number", "label": "Structure length",
                         "min": 2, "max": 50, "step": 1},
        "structure_atr_filter": {"default": 0.0, "type": "number",
                                 "label": "Structure ATR filter (0 = off)",
                                 "min": 0.0, "max": 10.0, "step": 0.25},
        "allow_long": {"default": True, "type": "bool", "label": "Long enabled"},
        "allow_short": {"default": True, "type": "bool", "label": "Short enabled"},
        "risk_reward": {"default": 2.0, "type": "number", "label": "Risk / Reward",
                        "min": 0.25, "max": 10, "step": 0.25},
        "sl_buffer_ticks": {"default": 2, "type": "number", "label": "Stop buffer (ticks)",
                            "min": 0, "max": 200, "step": 1},
        "min_sl_points": {"default": 0.0, "type": "number", "label": "Minimum SL distance (points)",
                          "min": 0, "max": 500, "step": 1},
        "max_sl_points": {"default": 0.0, "type": "number",
                          "label": "Maximum SL distance (points, 0 = off)",
                          "min": 0, "max": 500, "step": 1},
        "entry_cutoff": {"default": "15:45", "type": "time", "label": "No entry after (NY)"},
        "force_close": {"default": "16:00", "type": "time", "label": "Force close at (NY)"},
    }

    # ── lifecycle ────────────────────────────────────────────────────────
    def initialize(self, context: StrategyContext) -> None:
        self.ctx = context
        context.set("phase", "IDLE")
        context.set("pending", None)
        self._apply_params()

    def _apply_params(self) -> None:
        ctx = self.ctx
        if ctx is None:
            return
        st = ctx.indicator("structure")
        st.params["swing_length"] = int(self.params["swing_length"])
        st.params["atr_filter"] = float(self.params.get("structure_atr_filter") or 0.0)

    # ── main loop ────────────────────────────────────────────────────────
    def on_bar(self, bar: Bar, ctx: StrategyContext) -> None:
        minutes = NY.minutes(bar.t)
        force = parse_hhmm(self.params["force_close"])
        cutoff = parse_hhmm(self.params["entry_cutoff"])

        if ctx.in_position and minutes >= force:
            ctx.close_position("force_close")
            ctx.set("phase", "CLOSED")
            return

        signal = self._signal(bar, ctx)
        if signal is None:
            return
        kind, direction, level, stop_ref = signal
        if direction == BULL and not self.params["allow_long"]:
            return
        if direction == BEAR and not self.params["allow_short"]:
            return
        if ctx.in_position:
            ctx.ignore("position already open", signal=kind)
            return
        if minutes >= cutoff:
            ctx.ignore("after entry cutoff", signal=kind)
            return
        self._enter(bar, ctx, kind, direction, level, stop_ref)

    # ── signal ───────────────────────────────────────────────────────────
    def _signal(self, bar: Bar, ctx: StrategyContext) -> tuple | None:
        st = ctx.indicator("structure")
        mode = self.params["signal"]

        def fresh(rec: dict | None) -> bool:
            return bool(rec) and rec.get("time") == bar.t

        # a CHoCH has priority: it is the reversal of the leg
        if mode in ("choch", "both") and fresh(st.last_choch):
            rec = st.last_choch
            return ("choch", BULL if rec["direction"] == BULL else BEAR,
                    rec.get("level"), rec.get("stopReference"))
        if mode in ("bos", "both") and fresh(st.last_bos):
            rec = st.last_bos
            return ("bos", BULL if rec["direction"] == BULL else BEAR,
                    rec.get("level"), rec.get("stopReference"))
        return None

    # ── entry ────────────────────────────────────────────────────────────
    def _enter(self, bar: Bar, ctx: StrategyContext, kind: str, direction: str,
               level: float | None, stop_ref: float | None) -> None:
        spec = ctx.engine.spec
        buffer = float(self.params["sl_buffer_ticks"]) * spec.tick_size
        if stop_ref is None:
            ctx.ignore("no protected level", signal=kind, direction=direction)
            return

        if direction == BULL:
            stop = float(stop_ref) - buffer
            risk = bar.c - stop
        else:
            stop = float(stop_ref) + buffer
            risk = stop - bar.c

        if risk <= 0:
            ctx.ignore("invalid stop distance", signal=kind, direction=direction)
            return
        min_sl = float(self.params["min_sl_points"])
        max_sl = float(self.params["max_sl_points"])
        if min_sl and risk < min_sl:
            ctx.ignore("stop distance below minimum", points=risk)
            return
        if max_sl and risk > max_sl:
            ctx.ignore("stop distance above maximum", points=risk)
            return

        rr = float(self.params["risk_reward"])
        meta = {
            "signal": kind,
            "structureLevel": level,
            "protectedLevel": stop_ref,
            "direction": direction,
            "entryReason": f"{kind.upper()} {direction} @ {level:.2f}",
            **{"rr": rr},
        }

        if direction == BULL:
            ctx.buy(1.0, stop_loss=stop, reason=f"structure_{kind}", tag=direction, meta=meta)
        else:
            ctx.sell(1.0, stop_loss=stop, reason=f"structure_{kind}", tag=direction, meta=meta)

        ctx.set("phase", "ENTRY_PENDING")
        ctx.note(f"{kind} {direction}", level=level, protected=stop_ref, stop=stop, rr=rr)

        # highlight the level that was broken
        if level is not None:
            colour = "#089981" if direction == BULL else "#f23645"
            ctx.annotate("horizontalLine", f"strat:{kind}:{bar.t}", startTime=bar.t,
                         endTime=None, availableAt=bar.t, price=float(level),
                         extendRight=False, status="active",
                         style={"color": colour, "lineWidth": 2, "lineStyle": 0},
                         label=kind.upper())

    # ── execution callbacks ──────────────────────────────────────────────
    def on_order_filled(self, order, ctx: StrategyContext) -> None:
        ctx.set("phase", "POSITION_OPEN")

    def on_trade_closed(self, trade, ctx: StrategyContext) -> None:
        ctx.set("phase", "CLOSED")

    def finalize(self, ctx: StrategyContext) -> None:
        pass

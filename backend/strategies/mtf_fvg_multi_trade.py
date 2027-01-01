"""mtf_fvg_multi_trade — the mtf_fvg_structure baseline without the implicit
restrictions of the previous implementation.

Audit of the previous strategy (``mtf_fvg_structure``):
* no daily / session cap *in code* (the 1.74 trades/day of the report is just
  the outcome: n_trades / n_distinct_entry_days);
* but a setup was **not cleared after an exit**, so no new setup could be armed
  until an opposite M5 FVG cancelled it — that is the real restriction;
* a touched zone stayed ``touched`` forever (no re-arm on a second retest);
* an unfilled limit was cancelled after ``limit_expiry_bars`` (60);
* one position at a time by construction.

This module removes the first two and adds a configurable daily cap plus the
two FVG reuse policies of the protocol.
"""
from __future__ import annotations

from typing import Any

from ..core.types import Bar
from ..core.tz import NY
from .base import StrategyContext
from .mtf_fvg_structure import MtfFvgStructure


class MtfFvgMultiTrade(MtfFvgStructure):
    id = "mtf_fvg_multi_trade"
    name = "MTF FVG (M5) + structure (M1) — multi-trade"
    version = "1.0.0"
    description = ("Same engine as mtf_fvg_structure (deepest FVG / limit entry / "
                   "opposite-FVG invalidation) but re-armed after every exit, "
                   "with a configurable daily cap and FVG reuse policy.")

    PARAMS = {
        **MtfFvgStructure.PARAMS,
        "fvg_mode": {"default": "deepest", "type": "select", "label": "FVG selection",
                     "options": [["first", "First touched"], ["deepest", "Deepest"],
                                 ["independent", "Independent"], ["merged", "Merged zone"]]},
        "entry_method": {"default": "fvg_limit", "type": "select", "label": "Entry method",
                         "options": [["direct", "Direct confirmation"],
                                     ["fvg_limit", "M1 FVG limit"]]},
        "invalidation": {"default": "opposite", "type": "select", "label": "Invalidation mode",
                         "options": [["opposite", "Opposite FVG"],
                                     ["opposite_c3", "Opposite FVG + 3rd candle liquidity"]]},
        "max_trades_per_day": {"default": 0, "type": "number",
                               "label": "Max trades per NY day (0 = unlimited)",
                               "min": 0, "max": 20, "step": 1},
        "fvg_reuse": {"default": "new", "type": "select", "label": "FVG reuse policy",
                      "options": [["new", "New FVG only"], ["existing", "Existing FVG reuse"]]},
    }

    def initialize(self, context: StrategyContext) -> None:
        super().initialize(context)
        self._day: int | None = None
        self._day_trades = 0
        self._day_pnl = 0.0
        self._last_entry_ts = 0
        self._last_exit_ts = 0
        self._prev_outcome = "none"
        self._prev_direction = ""

    # ── daily counters ───────────────────────────────────────────────────
    @staticmethod
    def _ny_day(ts: int) -> int:
        local = ts + NY.offset(ts)
        return int(local // 86400)

    def on_bar(self, bar: Bar, context: StrategyContext) -> None:
        day = self._ny_day(bar.t)
        if day != self._day:
            self._day = day
            self._day_trades = 0
            self._day_pnl = 0.0
        super().on_bar(bar, context)

    # ── reuse policy: only fresh zones when fvg_reuse == "new" ───────────
    def _candidates(self):
        zones = super()._candidates()
        if str(self.params["fvg_reuse"]) != "new" or not self._last_entry_ts:
            return zones
        fresh = [z for z in zones if z.ready_at > self._last_entry_ts]
        return fresh

    # ── re-arm + statistics on exit ──────────────────────────────────────
    def on_trade_closed(self, trade: Any, context: StrategyContext) -> None:
        records = getattr(context.engine, "trades", None) or []
        rec = records[-1] if records else None
        if rec is not None:
            reason = rec.exit_reason or "unknown"
            self._prev_outcome = ("tp2" if "take_profit" in (rec.exit_detail or "")
                                  else "stop_loss" if reason == "stop_loss" else reason)
            self._prev_direction = rec.direction
            self._day_pnl += float(rec.dollars)
            self._last_exit_ts = rec.exit_time or context.now
        self.setup = None                    # a new setup needs a new retest
        for z in self.zones.values():        # a second retest may re-arm a zone
            z.touched = False

    # ── entry gate: daily cap ────────────────────────────────────────────
    def _day_count(self, ctx: StrategyContext, bar: Bar) -> int:
        """Trades already opened (filled or pending) on this New York day."""
        day = self._ny_day(bar.t)
        n = 0
        for tr in getattr(ctx.engine, "trades", None) or []:
            if self._ny_day(tr.entry_time) == day:
                n += 1
        for o in getattr(ctx.engine, "pending", None) or []:
            created = getattr(o, "created_at", 0)
            if self._ny_day(created) == day:
                n += 1
        return n

    def _place_or_fill(self, bar: Bar, ctx: StrategyContext) -> None:
        cap = int(self.params["max_trades_per_day"] or 0)
        setup = self.setup
        if cap and setup is not None and not setup.done:
            if self._day_count(ctx, bar) >= cap:
                self._cancel_setup(ctx, "max trades per day reached")
                return
        placed_before = bool(setup.done) if setup is not None else False
        super()._place_or_fill(bar, ctx)
        if setup is not None and setup.done and not placed_before:
            # an order has just been submitted: the "new FVG" policy requires a
            # M5 zone confirmed *after* this entry
            self._last_entry_ts = bar.t

    def _meta(self, setup, method: str) -> dict:
        meta = super()._meta(setup, method)
        ctx = self.ctx
        bar = getattr(ctx, "bar", None)
        meta.update({
            "dayTradeNo": (self._day_count(ctx, bar) + 1) if (ctx and bar) else 1,
            "prevOutcome": self._prev_outcome,
            "prevDirection": self._prev_direction,
            "fvgReusePolicy": str(self.params["fvg_reuse"]),
            "dayPnlBefore": round(self._day_pnl, 2),
        })
        return meta

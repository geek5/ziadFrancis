"""Session Liquidity + CHoCH with the HH/LL sequence (variant of v2).

Same cycle as ``session_liquidity_choch`` (session close → bias reset → sweep →
CHoCH → entry, structural stop, blocks after a stop / a take profit), with one
extra requirement on the structure before a CHoCH is accepted:

* **bearish CHoCH** — a confirmed **Higher High** must exist first, then the
  close breaks the protected swing low and prints a **Lower Low**: that break
  *is* the CHoCH;
* **bullish CHoCH** (mirror) — a confirmed **Lower Low** first, then the close
  breaks the protected swing high and prints a **Higher High**.

Any other CHoCH (a break without the HH/LL sequence before it) is ignored.  The
HH/LL flags are reset at every session cycle reset and after each accepted
CHoCH, so intermediate structures that do not follow the sequence never count.
"""
from __future__ import annotations

from ..core.types import Bar
from .base import BEAR, BULL, StrategyContext
from .session_liquidity_choch import (
    BEARISH,
    BULLISH,
    NEUTRAL,
    SessionLiquidityChoch,
)


class SessionLiquidityChochSequence(SessionLiquidityChoch):
    id = "session_liquidity_choch_seq"
    name = "Session Liquidity + CHoCH (HH/LL sequence)"
    version = "1.0.0"
    description = ("Session liquidity, bias and CHoCH as in v2, but a CHoCH only "
                   "counts when a confirmed HH (bearish) or LL (bullish) came "
                   "first — the break of the protected swing is the CHoCH.")

    # ── lifecycle ────────────────────────────────────────────────────────
    def initialize(self, context: StrategyContext) -> None:
        super().initialize(context)
        context.set("swings_seen", 0)
        context.set("last_sh", None)
        context.set("last_sl", None)
        context.set("hh_time", None)
        context.set("ll_time", None)
        context.set("seq_anchor", 0)

    # ── main loop ────────────────────────────────────────────────────────
    def on_bar(self, bar: Bar, ctx: StrategyContext) -> None:
        self._track_swings(ctx)
        super().on_bar(bar, ctx)

    # ── swing sequence tracking ──────────────────────────────────────────
    def _track_swings(self, ctx: StrategyContext) -> None:
        """Flag the confirmed Higher Highs and Lower Lows of the structure."""
        structure = ctx.indicator("structure")
        swings = getattr(structure, "swings", [])
        seen = int(ctx.get("swings_seen", 0) or 0)
        if seen > len(swings):
            seen = 0
        for sw in swings[seen:]:
            if sw.kind == "high":
                previous = ctx.get("last_sh")
                if previous is not None and sw.price > previous:
                    ctx.set("hh_time", sw.confirmed_at)
                    ctx.note("structure: HH confirmed", price=sw.price,
                             previousSwHigh=previous, time=sw.confirmed_at)
                ctx.set("last_sh", sw.price)
            else:
                previous = ctx.get("last_sl")
                if previous is not None and sw.price < previous:
                    ctx.set("ll_time", sw.confirmed_at)
                    ctx.note("structure: LL confirmed", price=sw.price,
                             previousSwLow=previous, time=sw.confirmed_at)
                ctx.set("last_sl", sw.price)
        ctx.set("swings_seen", len(swings))

    def _sequence_ok(self, ctx: StrategyContext, direction: str) -> bool:
        anchor = ctx.get("seq_anchor") or 0
        if direction == BEAR:
            stamp = ctx.get("hh_time")           # bearish CHoCH needs a HH first
        else:
            stamp = ctx.get("ll_time")           # bullish CHoCH needs a LL first
        return bool(stamp) and stamp > anchor

    # ── session close → also restarts the sequence ───────────────────────
    def _roll_cycle(self, bar: Bar, ctx: StrategyContext) -> None:
        before = (ctx.get("cycle") or {}).get("key")
        super()._roll_cycle(bar, ctx)
        after = (ctx.get("cycle") or {}).get("key")
        if after and after != before:
            ctx.set("seq_anchor", bar.t)

    # ── entry: only a CHoCH that follows the HH/LL sequence ──────────────
    def _check_entry(self, bar: Bar, ctx: StrategyContext) -> None:
        bias = ctx.get("bias", NEUTRAL)
        sweep = ctx.get("sweep")
        structure = ctx.indicator("structure")
        rec = structure.last_choch
        fresh = bool(rec) and rec.get("time") == bar.t
        if fresh and bias != NEUTRAL and sweep and not ctx.get("invalid"):
            want = BULL if bias == BULLISH else BEAR
            if rec["direction"] == want and not self._sequence_ok(ctx, want):
                need = "HH" if want == BEAR else "LL"
                ctx.ignore("structure sequence not respected (no confirmed %s first)" % need,
                           bias=bias, direction=rec["direction"])
                ctx.note("CHoCH rejected: no confirmed %s before the break" % need,
                         direction=rec["direction"], bias=bias,
                         anchor=ctx.get("seq_anchor"), hh=ctx.get("hh_time"),
                         ll=ctx.get("ll_time"))
                return

        phase_before = ctx.get("phase")
        super()._check_entry(bar, ctx)
        if ctx.get("phase") == "ENTRY_PENDING" and phase_before != "ENTRY_PENDING":
            # a new leg starts: the next CHoCH needs its own HH / LL
            ctx.set("seq_anchor", bar.t)

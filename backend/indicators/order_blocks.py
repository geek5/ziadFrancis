"""Order Blocks and Breaker Blocks.

Definition
----------
A **bullish order block** is the last bearish candle before an impulsive leg
that *closes* above the most recent confirmed swing high.  Its zone is the
candle body extended to the wick (``[low, high]`` or ``[min(open,close), high]``
depending on ``use_body``).  A **bearish order block** is symmetric.

A block becomes **mitigated** when price trades back into the zone and
**invalidated** when a candle closes beyond its far side.  An invalidated
order block turns into a **breaker block** (polarity flipped) which stays
relevant until it is invalidated again.
"""
from __future__ import annotations

from dataclasses import dataclass

from ..core.types import Bar
from ..core.visuals import rgba
from .base import BaseIndicator, IndicatorContext


@dataclass
class OrderBlock:
    oid: int
    direction: str
    top: float
    bottom: float
    start_time: int
    available_at: int
    status: str = "active"
    mitigated_at: int | None = None
    invalidated_at: int | None = None
    breaker: bool = False
    origin_price: float = 0.0
    #: last closed bar time the box is drawn up to (never a future bar)
    end_time: int | None = None

    @property
    def mid(self) -> float:
        return (self.top + self.bottom) / 2


class OrderBlocks(BaseIndicator):
    id = "order_blocks"
    name = "Order Blocks"
    version = "1.1.0"
    description = "Order Blocks + Breaker Blocks built on structural breaks."
    category = "structure"
    candle_priority = 55
    PARAMS = {
        "swing_length": {"default": 5, "type": "number", "label": "Structure swing length", "min": 1, "max": 50, "step": 1},
        "use_body": {"default": False, "type": "bool", "label": "Body only (ignore wicks)"},
        "show_breakers": {"default": True, "type": "bool", "label": "Show breakers"},
        "max_blocks": {"default": 30, "type": "number", "label": "Max drawn blocks", "min": 5, "max": 500, "step": 5},
        "bull_color": {"default": "#089981", "type": "color", "label": "Bullish colour"},
        "bear_color": {"default": "#f23645", "type": "color", "label": "Bearish colour"},
    }

    def _reset(self) -> None:
        self.blocks: list[OrderBlock] = []
        self.highs: list[float] = []
        self.lows: list[float] = []
        self.opens: list[float] = []
        self.closes: list[float] = []
        self.ts: list[int] = []
        self.i = -1
        self.L = int(self.params["swing_length"])
        self.swing_high: tuple[int, float] | None = None
        self.swing_low: tuple[int, float] | None = None
        self._seq = 0

    # ── per bar ──────────────────────────────────────────────────────────
    def on_bar(self, bar: Bar, context: IndicatorContext | None = None) -> None:
        self.i += 1
        self.highs.append(bar.h); self.lows.append(bar.l)
        self.opens.append(bar.o); self.closes.append(bar.c); self.ts.append(bar.t)
        self._pivots(bar)
        self._structural_break(bar)
        self._manage(bar)
        self._extend_open(bar)

    def _pivots(self, bar: Bar) -> None:
        i = self.i - self.L
        if i < self.L:
            return
        if (self.highs[i] >= max(self.highs[i - self.L:i])
                and self.highs[i] > max(self.highs[i + 1:i + self.L + 1])):
            self.swing_high = (i, self.highs[i])
        if (self.lows[i] <= min(self.lows[i - self.L:i])
                and self.lows[i] < min(self.lows[i + 1:i + self.L + 1])):
            self.swing_low = (i, self.lows[i])

    def _structural_break(self, bar: Bar) -> None:
        if self.swing_high and self.i > self.swing_high[0] and bar.c > self.swing_high[1]:
            k = self._last_opposite(bar, bearish=True)
            if k is not None:
                self._create("bullish", k, bar)
            self.swing_high = None
        elif self.swing_low and self.i > self.swing_low[0] and bar.c < self.swing_low[1]:
            k = self._last_opposite(bar, bearish=False)
            if k is not None:
                self._create("bearish", k, bar)
            self.swing_low = None

    def _last_opposite(self, bar: Bar, bearish: bool) -> int | None:
        """Last opposite-coloured candle in the 10 bars before the break."""
        for k in range(self.i - 1, max(-1, self.i - 11), -1):
            if bearish and self.closes[k] < self.opens[k]:
                return k
            if not bearish and self.closes[k] > self.opens[k]:
                return k
        return None

    def _create(self, direction: str, k: int, bar: Bar) -> None:
        body_top = max(self.opens[k], self.closes[k])
        body_bottom = min(self.opens[k], self.closes[k])
        top = body_top if self.params["use_body"] else self.highs[k]
        bottom = body_bottom if self.params["use_body"] else self.lows[k]
        if top <= bottom:
            return
        self._seq += 1
        ob = OrderBlock(self._seq, direction, top, bottom, self.ts[k], available_at=bar.t,
                        end_time=bar.t)
        self.blocks.append(ob)
        self.emit("order_block", bar, direction=direction, level=ob.mid, top=top,
                  bottom=bottom, orderBlockId=ob.oid, originTime=ob.start_time)
        self._draw(ob)

    def _manage(self, bar: Bar) -> None:
        for ob in self.blocks:
            if ob.available_at >= bar.t:
                continue
            if ob.status == "active":
                if ob.direction == "bullish" and bar.l <= ob.top and bar.l >= ob.bottom:
                    ob.status = "mitigated"
                    ob.mitigated_at = bar.t
                    ob.end_time = bar.t
                    self._draw(ob)
                elif ob.direction == "bearish" and bar.h >= ob.bottom and bar.h <= ob.top:
                    ob.status = "mitigated"
                    ob.mitigated_at = bar.t
                    ob.end_time = bar.t
                    self._draw(ob)
            # invalidation: close beyond the far side
            if ob.status != "invalidated":
                if ob.direction == "bullish" and bar.c < ob.bottom:
                    self._invalidate(ob, bar)
                elif ob.direction == "bearish" and bar.c > ob.top:
                    self._invalidate(ob, bar)

    def _extend_open(self, bar: Bar) -> None:
        """Grow every still-open box by one closed candle (no chart-edge run-on)."""
        for ob in self.blocks:
            if ob.status == "active" and ob.end_time != bar.t:
                ob.end_time = bar.t
                self._draw(ob)

    def _invalidate(self, ob: OrderBlock, bar: Bar) -> None:
        ob.status = "invalidated"
        ob.invalidated_at = bar.t
        ob.end_time = bar.t
        self._draw(ob)
        self.emit("order_block_invalidated", bar, direction=ob.direction, level=ob.mid,
                  orderBlockId=ob.oid)
        if self.params["show_breakers"]:
            self._seq += 1
            br = OrderBlock(self._seq, "bearish" if ob.direction == "bullish" else "bullish",
                            ob.top, ob.bottom, ob.start_time, available_at=bar.t, breaker=True,
                            origin_price=ob.mid, end_time=bar.t)
            self.blocks.append(br)
            self.emit("breaker_block", bar, direction=br.direction, level=br.mid,
                      top=br.top, bottom=br.bottom, orderBlockId=br.oid)
            self._draw(br)

    def _draw(self, ob: OrderBlock) -> None:
        bull = ob.direction == "bullish"
        col = self.params["bull_color"] if bull else self.params["bear_color"]
        if ob.breaker:
            col = "#b25b9e" if bull else "#7d5bb2"
        opacity = {"active": 0.14, "mitigated": 0.08, "invalidated": 0.03}[ob.status]
        wid = f"ob:{ob.oid}"
        self.put_visual(self.make_visual(
            "rectangle", wid, start=ob.start_time, end=ob.end_time, available_at=ob.available_at,
            status=ob.status, top=ob.top, bottom=ob.bottom, direction=ob.direction,
            extendRight=False,
            style={"fillColor": rgba(col, opacity), "borderColor": rgba(col, 0.55), "borderWidth": 1},
            label=("Breaker" if ob.breaker else "OB") + (" ↑" if bull else " ↓"),
            breaker=ob.breaker,
        ))
        cap = int(self.params["max_blocks"])
        if len(self.blocks) > cap:
            for old in self.blocks[:-cap]:
                self.visuals.pop(f"ob:{old.oid}", None)
            del self.blocks[:-cap]

    # ── strategy API ─────────────────────────────────────────────────────
    def nearest(self, price: float, direction: str | None = None) -> OrderBlock | None:
        best, dist = None, float("inf")
        for ob in self.blocks:
            if ob.status == "invalidated":
                continue
            if direction and ob.direction != direction:
                continue
            d = abs(ob.mid - price)
            if d < dist:
                best, dist = ob, d
        return best

    def get_state(self) -> dict:
        live = [b for b in self.blocks if b.status != "invalidated"]
        return {
            "active": len([b for b in live if b.status == "active"]),
            "breakers": len([b for b in live if b.breaker]),
            "nearestBull": (lambda o: {"top": o.top, "bottom": o.bottom, "status": o.status} if o else None)(
                self.nearest(0, "bullish")),
        }

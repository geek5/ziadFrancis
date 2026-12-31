"""Volume Imbalance (VI).

A Volume Imbalance is **not** a Fair Value Gap.  A FVG is a gap between two
wicks (``low[i] > high[i-2]``, a 3-candle pattern); a VI is a gap between two
**bodies** on two consecutive candles while the wicks still overlap:

* Bullish VI — ``close[i-1] < open[i]`` and ``low[i] <= high[i-1]``
  → zone ``[close[i-1], open[i]]``.
* Bearish VI — ``close[i-1] > open[i]`` and ``high[i] >= low[i-1]``
  → zone ``[open[i], close[i-1]]``.

The zone is published at the close of candle ``i``.  It is filled when the
price trades back through the whole gap.
"""
from __future__ import annotations

from dataclasses import dataclass

from ..core.types import Bar
from ..core.visuals import rgba
from .base import BaseIndicator, IndicatorContext


@dataclass
class Imbalance:
    iid: int
    direction: str
    top: float
    bottom: float
    time: int
    available_at: int
    status: str = "active"
    filled_at: int | None = None
    #: last closed bar time the box is drawn up to (never a future bar)
    end_time: int | None = None

    @property
    def mid(self) -> float:
        return (self.top + self.bottom) / 2


class VolumeImbalance(BaseIndicator):
    id = "volume_imbalance"
    name = "Volume Imbalance"
    version = "1.1.0"
    description = "Body-to-body gap between two consecutive candles (distinct from FVG)."
    category = "imbalance"
    candle_priority = 42
    PARAMS = {
        "min_size": {"default": 0.0, "type": "number", "label": "Minimum size (price)", "min": 0, "step": 0.25},
        "max_zones": {"default": 40, "type": "number", "label": "Max drawn zones", "min": 5, "max": 500, "step": 5},
        "bull_color": {"default": "#26a69a", "type": "color", "label": "Bullish colour"},
        "bear_color": {"default": "#ef5350", "type": "color", "label": "Bearish colour"},
    }

    def _reset(self) -> None:
        self.items: list[Imbalance] = []
        self._prev: tuple[float, float, float, float, int] | None = None
        self._seq = 0

    def on_bar(self, bar: Bar, context: IndicatorContext | None = None) -> None:
        prev = self._prev
        if prev is not None:
            po, ph, pl, pc, pt = prev
            minsize = float(self.params["min_size"])
            if bar.o > pc and bar.l <= ph and (bar.o - pc) >= minsize:
                self._add("bullish", top=bar.o, bottom=pc, bar=bar)
            elif bar.o < pc and bar.h >= pl and (pc - bar.o) >= minsize:
                self._add("bearish", top=pc, bottom=bar.o, bar=bar)
        self._fill_check(bar)
        self._extend_open(bar)
        self._prev = (bar.o, bar.h, bar.l, bar.c, bar.t)

    def _add(self, direction: str, top: float, bottom: float, bar: Bar) -> None:
        self._seq += 1
        it = Imbalance(self._seq, direction, top, bottom, bar.t, available_at=bar.t,
                       end_time=bar.t)
        self.items.append(it)
        self.emit("volume_imbalance", bar, direction=direction, level=it.mid, imbalanceId=it.iid)
        self._draw(it)

    def _fill_check(self, bar: Bar) -> None:
        for it in self.items:
            if it.available_at >= bar.t or it.status != "active":
                continue
            price = bar.c
            if it.direction == "bullish" and price < it.bottom:
                it.status = "filled"
                it.filled_at = bar.t
                it.end_time = bar.t
                self._draw(it)
            elif it.direction == "bearish" and price > it.top:
                it.status = "filled"
                it.filled_at = bar.t
                it.end_time = bar.t
                self._draw(it)

    def _extend_open(self, bar: Bar) -> None:
        """Grow every still-active box by one closed candle (no chart-edge run-on)."""
        for it in self.items:
            if it.status == "active" and it.end_time != bar.t:
                it.end_time = bar.t
                self._draw(it)

    def _draw(self, it: Imbalance) -> None:
        col = self.params["bull_color"] if it.direction == "bullish" else self.params["bear_color"]
        wid = f"vi:{it.iid}"
        self.put_visual(self.make_visual(
            "rectangle", wid, start=it.time, end=it.end_time, available_at=it.available_at,
            status="active" if it.status == "active" else "invalidated",
            top=it.top, bottom=it.bottom, direction=it.direction,
            extendRight=False,
            style={"fillColor": rgba(col, 0.18 if it.status == "active" else 0.05),
                   "borderColor": rgba(col, 0.55), "borderWidth": 1},
            label="VI",
        ))
        cap = int(self.params["max_zones"])
        if len(self.items) > cap:
            for old in self.items[:-cap]:
                self.visuals.pop(f"vi:{old.iid}", None)
            del self.items[:-cap]

    def active(self, direction: str | None = None) -> list[Imbalance]:
        out = [i for i in self.items if i.status == "active"]
        return [i for i in out if i.direction == direction] if direction else out

    def get_state(self) -> dict:
        return {"active": len(self.active()), "total": self._seq}

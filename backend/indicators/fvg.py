"""Fair Value Gap (FVG) and Inverse Fair Value Gap (IFVG).

Definition
----------
Bullish FVG: a 3-candle pattern where ``low[i] > high[i-2]``.  The gap zone is
``[high[i-2], low[i]]``.  It is published at the **close** of candle ``i``
(``availableAt = close time``) because it needs that candle's low.
Bearish FVG is symmetric: ``high[i] < low[i-2]``, zone ``[high[i], low[i-2]]``.

Life cycle
----------
* ``active``      — untouched.
* ``mitigated``   — price entered the zone (``high >= bottom`` for a bullish gap).
* ``invalidated`` — price closed through the far side: the gap is filled.  The
  zone is then handed over to the *Inverse* FVG list (IFVG), where it is drawn
  with the opposite polarity and can act as support/resistance.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from ..core.types import Bar
from ..core.visuals import rgba
from .base import BaseIndicator, IndicatorContext

BULL_COLOR = "#089981"
BEAR_COLOR = "#f23645"
BULL = "bullish"
BEAR = "bearish"


@dataclass
class Zone:
    zid: str
    direction: str
    top: float
    bottom: float
    start_time: int
    available_at: int
    status: str = "active"
    mitigated_at: int | None = None
    invalidated_at: int | None = None
    origin_time: int = 0
    inverse: bool = False
    #: right edge of the box = the 3rd candle of the pattern (never a future bar)
    end_time: int | None = None

    @property
    def mid(self) -> float:
        return (self.top + self.bottom) / 2

    def to_dict(self) -> dict:
        return {"id": self.zid, "direction": self.direction, "top": self.top,
                "bottom": self.bottom, "startTime": self.start_time,
                "endTime": self.end_time,
                "availableAt": self.available_at, "status": self.status,
                "mitigatedAt": self.mitigated_at, "invalidatedAt": self.invalidated_at,
                "inverse": self.inverse}


class _ATR:
    """Internal Wilder ATR helper (kept local so FVG stays standalone)."""

    __slots__ = ("period", "prev_close", "atr", "n")

    def __init__(self, period: int = 14):
        self.period = max(1, period)
        self.prev_close: float | None = None
        self.atr: float | None = None
        self.n = 0

    def update(self, bar: Bar) -> float | None:
        if self.prev_close is None:
            self.prev_close = bar.c
            return None
        tr = max(bar.h - bar.l, abs(bar.h - self.prev_close), abs(bar.l - self.prev_close))
        self.prev_close = bar.c
        self.n += 1
        if self.atr is None:
            self.atr = tr if self.n >= 1 else None
        else:
            self.atr = (self.atr * (self.period - 1) + tr) / self.period
        return self.atr


class FairValueGap(BaseIndicator):
    id = "fvg"
    name = "Fair Value Gap"
    version = "1.2.0"
    description = "Fair Value Gaps and their Inverse (IFVG) after inversion."
    category = "imbalance"
    candle_priority = 40
    PARAMS = {
        "min_atr": {"default": 0.0, "type": "number", "label": "Minimum gap size (ATR fraction)", "min": 0, "max": 3, "step": 0.05},
        "atr_period": {"default": 14, "type": "number", "label": "ATR period", "min": 2, "max": 100, "step": 1},
        "mitigation": {"default": "wick", "type": "select", "label": "Mitigation mode",
                       "options": [["close", "Close"], ["wick", "Wick"], ["avg", "Midpoint"]]},
        "inverse": {"default": True, "type": "bool", "label": "Track IFVG"},
        "max_zones": {"default": 200, "type": "number", "label": "Max drawn zones", "min": 5, "max": 500, "step": 5},
        "show_midline": {"default": False, "type": "bool", "label": "Show midline"},
        "bull_color": {"default": BULL_COLOR, "type": "color", "label": "Bullish colour"},
        "bear_color": {"default": BEAR_COLOR, "type": "color", "label": "Bearish colour"},
    }

    def _reset(self) -> None:
        self.atr = _ATR(int(self.params["atr_period"]))
        self.zones: list[Zone] = []
        self.ifvgs: list[Zone] = []
        self._n = 0
        self._recent: list[int] = []                          # last 3 bar times
        self._bar2: tuple[float, float, int] | None = None   # (high, low, time) of i-2
        self._last: tuple[float, float, float, float, int] | None = None  # o,h,l,c,t
        self._seq = 0

    # ── per bar ──────────────────────────────────────────────────────────
    def on_bar(self, bar: Bar, context: IndicatorContext | None = None) -> None:
        self._n += 1
        self._recent = (self._recent + [bar.t])[-3:]
        atr = self.atr.update(bar)
        self._maybe_create(bar, atr)
        self._update_zones(bar)
        self._update_ifvgs(bar)
        # shift the 3-candle window
        self._bar2 = (self._last[1], self._last[2], self._last[4]) if self._last else None
        self._last = (bar.o, bar.h, bar.l, bar.c, bar.t)

    def _maybe_create(self, bar: Bar, atr: float | None) -> None:
        if self._bar2 is None or self._last is None or atr is None:
            return
        threshold = float(self.params["min_atr"]) * atr
        prev_high, prev_low, prev_time = self._bar2
        mid_open, mid_high, mid_low, mid_close, mid_time = self._last
        if bar.l > prev_high and (bar.l - prev_high) >= threshold and mid_close > mid_low:
            self._add(BULL, top=bar.l, bottom=prev_high, start=prev_time, p2=mid_time, bar=bar)
        elif bar.h < prev_low and (prev_low - bar.h) >= threshold and mid_close < mid_high:
            self._add(BEAR, top=prev_low, bottom=bar.h, start=prev_time, p2=mid_time, bar=bar)

    def _add(self, direction: str, top: float, bottom: float, start: int, p2: int, bar: Bar) -> None:
        if top <= bottom:
            return
        self._seq += 1
        z = Zone(self._seq, direction, top, bottom, start, available_at=bar.t,
                 origin_time=p2, end_time=bar.t)
        self.zones.append(z)
        self.emit("fvg", bar, direction="bullish" if direction == BULL else "bearish",
                  level=z.mid, fvgId=z.zid, top=z.top, bottom=z.bottom)
        self._draw(z)

    def _update_zones(self, bar: Bar) -> None:
        mode = self.params["mitigation"]
        for z in list(self.zones):
            if z.available_at >= bar.t:
                continue
            low_, high_ = _range(bar, mode)
            # mitigated: the price trades inside the gap
            if z.status == "active" and high_ >= z.bottom and low_ <= z.top:
                z.status = "mitigated"
                z.mitigated_at = bar.t
                self._draw(z)
                self.emit("fvg_mitigated", bar, direction="bullish" if z.direction == BULL else "bearish",
                          level=z.mid, fvgId=z.zid)
            # invalidated: the price goes through the far side of the gap
            through = low_ < z.bottom if z.direction == BULL else high_ > z.top
            if z.status != "invalidated" and through:
                z.status = "invalidated"
                z.invalidated_at = bar.t
                self._draw(z)
                if self.params["inverse"]:
                    self._invert(z, bar)

    def _invert(self, z: Zone, bar: Bar) -> None:
        self._seq += 1
        # the inverse box is drawn on its own 3 candles: the two before the
        # inversion candle and the inversion candle itself (compact, like the FVG)
        inv_start = self._recent[0] if len(self._recent) >= 3 else z.start_time
        inv = Zone(self._seq, BEAR if z.direction == BULL else BULL, z.top, z.bottom,
                   inv_start, available_at=bar.t, origin_time=z.start_time,
                   inverse=True, end_time=bar.t)
        self.ifvgs.append(inv)
        self._draw(inv)
        self.emit("ifvg", bar, direction="bearish" if inv.direction == BEAR else "bullish",
                  level=inv.mid, fvgId=inv.zid, top=inv.top, bottom=inv.bottom)

    def _update_ifvgs(self, bar: Bar) -> None:
        mode = self.params["mitigation"]
        for z in list(self.ifvgs):
            if z.available_at >= bar.t:
                continue
            low_, high_ = _range(bar, mode)
            through = low_ < z.bottom if z.direction == BULL else high_ > z.top
            if z.status != "invalidated" and through:
                z.status = "invalidated"
                z.invalidated_at = bar.t
                self._draw(z)

    # ── drawing ──────────────────────────────────────────────────────────
    def _draw(self, z: Zone) -> None:
        bull = z.direction == BULL
        base_col = self.params["bull_color"] if bull else self.params["bear_color"]
        col = base_col if not z.inverse else ("#b25b9e" if bull else "#9e5bb2")
        # light translucent fill: the gap stays readable without hiding candles
        opacity = {"active": 0.13, "mitigated": 0.08, "invalidated": 0.05}[z.status]
        wid = f"fvg:{'inv' if z.inverse else 'gap'}:{z.zid}"
        label = ("IFVG" if z.inverse else "FVG") + (" ↑" if bull else " ↓")
        self.put_visual(self.make_visual(
            "rectangle", wid, start=z.start_time, end=z.end_time,
            available_at=z.available_at,
            status=z.status, top=z.top, bottom=z.bottom,
            direction="bullish" if bull else "bearish", extendRight=False,
            # the box covers the 3 candles that form the gap (candle 1 -> 3),
            # light fill plus two thin horizontal edges only
            style={"fillColor": rgba(col, opacity), "borderColor": rgba(col, 0.55),
                   "borderWidth": 1, "borderSides": "tb"},
            label=label, inverse=z.inverse,
        ))
        mid_id = f"{wid}:mid"
        if self.params["show_midline"] and z.status == "active":
            self.put_visual(self.make_visual(
                "horizontalLine", mid_id, start=z.start_time, end=z.end_time,
                available_at=z.available_at, status=z.status, price=z.mid,
                extendRight=False,
                style={"color": rgba(col, 0.45), "lineWidth": 1, "lineStyle": 2},
            ))
        else:
            # a mitigated/invalidated zone no longer shows a midline
            self.visuals.pop(mid_id, None)
        self._prune()

    def _prune(self) -> None:
        cap = int(self.params["max_zones"])
        for lst, pfx in ((self.zones, "fvg:gap"), (self.ifvgs, "fvg:inv")):
            if len(lst) > cap:
                for z in lst[:-cap]:
                    self.visuals.pop(f"{pfx}:{z.zid}", None)
                    self.visuals.pop(f"{pfx}:{z.zid}:mid", None)
                del lst[:-cap]

    # ── strategy API ─────────────────────────────────────────────────────
    def active_zones(self, direction: str | None = None) -> list[Zone]:
        out = [z for z in self.zones if z.status != "invalidated"]
        if direction:
            out = [z for z in out if z.direction == direction]
        return out

    def price_in_zone(self, price: float) -> Zone | None:
        for z in reversed(self.zones):
            if z.status != "invalidated" and z.bottom <= price <= z.top:
                return z
        return None

    def get_state(self) -> dict:
        return {
            "active": len([z for z in self.zones if z.status == "active"]),
            "mitigated": len([z for z in self.zones if z.status == "mitigated"]),
            "ifvg": len([z for z in self.ifvgs if z.status != "invalidated"]),
            "zones": [z.to_dict() for z in self.zones[-10:]],
        }


def _range(bar: Bar, mode: str) -> tuple[float, float]:
    """(low, high) of the bar as seen by the chosen mitigation mode."""
    if mode == "close":
        return min(bar.o, bar.c), max(bar.o, bar.c)
    if mode == "avg":
        mid = (bar.h + bar.l) / 2
        return mid, mid
    return bar.l, bar.h


def _hit(bar: Bar, mode: str, level: float, above: bool) -> bool:
    """True when the bar trades through ``level`` in the ``above`` direction."""
    if mode == "close":
        value = max(bar.o, bar.c) if above else min(bar.o, bar.c)
    elif mode == "avg":
        value = (bar.h + bar.l) / 2
    else:
        value = bar.h if above else bar.l
    return value > level if above else value < level

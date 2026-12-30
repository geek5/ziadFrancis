"""Premium / Discount zones.

The dealing range is defined by the most recent confirmed swing high and swing
low (``swing_length``).  ``equilibrium`` is the midpoint of that range:

* premium  — above equilibrium (sell zone),
* discount — below equilibrium (buy zone),
* OTE      — optional 62 %–79 % retracement band of the range.
"""
from __future__ import annotations

from ..core.types import Bar
from ..core.visuals import rgba
from .base import BaseIndicator, IndicatorContext


class PremiumDiscount(BaseIndicator):
    id = "premium_discount"
    name = "Premium / Discount"
    version = "1.0.0"
    description = "Dealing range with equilibrium, premium and discount zones."
    category = "structure"
    PARAMS = {
        "swing_length": {"default": 10, "type": "number", "label": "Swing length", "min": 1, "max": 100, "step": 1},
        "show_ote": {"default": False, "type": "bool", "label": "Show OTE band (62-79%)"},
        "premium_color": {"default": "#f23645", "type": "color", "label": "Premium colour"},
        "discount_color": {"default": "#089981", "type": "color", "label": "Discount colour"},
    }

    def _reset(self) -> None:
        self.highs: list[float] = []
        self.lows: list[float] = []
        self.ts: list[int] = []
        self.i = -1
        self.L = int(self.params["swing_length"])
        self.range_high: tuple[int, float] | None = None
        self.range_low: tuple[int, float] | None = None
        self._last_close = 0.0
        self._base = ""

    def on_bar(self, bar: Bar, context: IndicatorContext | None = None) -> None:
        self.i += 1
        self._last_close = bar.c
        self.highs.append(bar.h)
        self.lows.append(bar.l)
        self.ts.append(bar.t)
        i = self.i - self.L
        if i < self.L:
            return
        changed = False
        if (self.highs[i] >= max(self.highs[i - self.L:i])
                and self.highs[i] > max(self.highs[i + 1:i + self.L + 1])):
            self.range_high = (i, self.highs[i])
            changed = True
        if (self.lows[i] <= min(self.lows[i - self.L:i])
                and self.lows[i] < min(self.lows[i + 1:self.i + 1])):
            self.range_low = (i, self.lows[i])
            changed = True
        if changed and self.range_high and self.range_low:
            self._draw(bar)

    def _draw(self, bar: Bar) -> None:
        hi_idx, hi = self.range_high
        lo_idx, lo = self.range_low
        if hi <= lo:
            return
        eq = (hi + lo) / 2
        start = min(hi_idx, lo_idx)
        base = f"pd:{self.ts[start]}"
        self._base = base
        for vid in list(self.visuals):
            if vid.startswith("pd:") and not vid.startswith(base):
                del self.visuals[vid]
        self.put_visual(self.make_visual(
            "rectangle", f"{base}:premium", start=self.ts[start], end=None,
            available_at=bar.t, status="active", top=hi, bottom=eq,
            style={"fillColor": rgba(self.params["premium_color"], 0.06),
                   "borderColor": rgba(self.params["premium_color"], 0.35), "borderWidth": 1},
            extendRight=True, label="Premium",
        ))
        self.put_visual(self.make_visual(
            "rectangle", f"{base}:discount", start=self.ts[start], end=None,
            available_at=bar.t, status="active", top=eq, bottom=lo,
            style={"fillColor": rgba(self.params["discount_color"], 0.06),
                   "borderColor": rgba(self.params["discount_color"], 0.35), "borderWidth": 1},
            extendRight=True, label="Discount",
        ))
        self.put_visual(self.make_visual(
            "horizontalLine", f"{base}:eq", start=self.ts[start], end=None,
            available_at=bar.t, status="active", price=eq, extendRight=True,
            style={"color": "#c8cdd6", "lineWidth": 1, "lineStyle": 2}, label="EQ",
        ))
        if self.params["show_ote"]:
            ote_lo = lo + 0.62 * (hi - lo)
            ote_hi = lo + 0.79 * (hi - lo)
            self.put_visual(self.make_visual(
                "rectangle", f"{base}:ote", start=self.ts[start], end=None,
                available_at=bar.t, status="active", top=ote_hi, bottom=ote_lo,
                style={"fillColor": rgba("#b25b9e", 0.08),
                       "borderColor": rgba("#b25b9e", 0.3), "borderWidth": 1},
                extendRight=True, label="OTE",
            ))

    # ── strategy API ─────────────────────────────────────────────────────
    def get_state(self) -> dict:
        if not self.range_high or not self.range_low:
            return {}
        hi, lo = self.range_high[1], self.range_low[1]
        eq = (hi + lo) / 2
        return {"high": hi, "low": lo, "equilibrium": eq,
                "zone": "premium" if self._last_close > eq else "discount"}

    def zone(self, price: float) -> str:
        st = self.get_state()
        if not st:
            return "unknown"
        return "premium" if price > st["equilibrium"] else "discount"

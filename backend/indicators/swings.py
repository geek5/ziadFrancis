"""Swing High / Swing Low with HH / HL / LH / LL labels."""
from __future__ import annotations

from ..core.types import Bar
from ..core.visuals import rgba
from .base import BaseIndicator, IndicatorContext


class Swings(BaseIndicator):
    id = "swings"
    name = "Swing High / Swing Low"
    version = "1.0.0"
    description = "Confirmed pivots labelled HH / HL / LH / LL."
    category = "structure"
    PARAMS = {
        "left": {"default": 5, "type": "number", "label": "Bars to the left", "min": 1, "max": 100, "step": 1},
        "right": {"default": 5, "type": "number", "label": "Bars to the right", "min": 1, "max": 100, "step": 1},
        "max_labels": {"default": 200, "type": "number", "label": "Max labels", "min": 10, "max": 5000, "step": 10},
        "bull_color": {"default": "#089981", "type": "color", "label": "Bullish colour"},
        "bear_color": {"default": "#f23645", "type": "color", "label": "Bearish colour"},
    }

    def _reset(self) -> None:
        self.highs: list[float] = []
        self.lows: list[float] = []
        self.ts: list[int] = []
        self.i = -1
        self.left = int(self.params["left"])
        self.right = int(self.params["right"])
        self.prev_high: float | None = None
        self.prev_low: float | None = None
        self.swings: list[dict] = []
        self._order: list[str] = []

    def on_bar(self, bar: Bar, context: IndicatorContext | None = None) -> None:
        self.i += 1
        self.highs.append(bar.h)
        self.lows.append(bar.l)
        self.ts.append(bar.t)
        i = self.i - self.right
        if i < self.left:
            return
        if (self.highs[i] >= max(self.highs[i - self.left:i])
                and self.highs[i] > max(self.highs[i + 1:i + self.right + 1])):
            prefix = "H" if self.prev_high is None else ("HH" if self.highs[i] > self.prev_high else "LH")
            self.prev_high = self.highs[i]
            self._add(i, self.highs[i], "high", prefix, bar, self.params["bear_color"])
        if (self.lows[i] <= min(self.lows[i - self.left:i])
                and self.lows[i] < min(self.lows[i + 1:self.i + 1])):
            prefix = "L" if self.prev_low is None else ("HL" if self.lows[i] > self.prev_low else "LL")
            self.prev_low = self.lows[i]
            self._add(i, self.lows[i], "low", prefix, bar, self.params["bull_color"])

    def _add(self, i: int, price: float, kind: str, label: str, bar: Bar, color: str) -> None:
        rec = {"index": i, "time": self.ts[i], "price": price, "kind": kind,
               "label": label, "availableAt": bar.t}
        self.swings.append(rec)
        self.emit("swing_" + kind, bar, direction="bearish" if kind == "high" else "bullish",
                  price=price, level=price, label=label, swingTime=self.ts[i])
        self.put_visual(self.make_visual(
            "label", f"swing:{kind}:{i}", start=self.ts[i], end=self.ts[i],
            available_at=bar.t, status="active", price=price, text=label,
            position="above" if kind == "high" else "below",
            style={"color": color, "backgroundColor": rgba(color, 0.15), "fontSize": 10},
        ))
        cap = int(self.params["max_labels"])
        if len(self.swings) > cap:
            for old in self.swings[:-cap]:
                self.visuals.pop(f"swing:{old['kind']}:{old['index']}", None)
            del self.swings[:-cap]

    def get_state(self) -> dict:
        last = self.swings[-1] if self.swings else None
        return {"last": last, "lastHigh": self.prev_high, "lastLow": self.prev_low,
                "count": len(self.swings)}

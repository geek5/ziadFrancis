"""BigBeluga — Smart Money Concepts (Python adaptation).

Original indicator: "Smart Money Concepts [BigBeluga]" version 1.0.0,
licensed under the Mozilla Public License 2.0 — © BigBeluga.
https://www.tradingview.com/u/BigBeluga/

This file is a faithful *incremental* port of the Pine logic:

* structure detection (BOS / CHoCH) with the ``Extreme Points`` and
  ``Adjusted Points`` modes,
* swing pivot tracking, structure sweeps (``x``),
* candle colouring driven by the structure trend,
* order blocks (length / full construction, close / wick / avg mitigation,
  breakers) and FVG (threshold, mitigation, breakers).

The Pine code is evaluated bar by bar; this port reproduces the same recurrence
so a full-series run and an incremental (replay) run produce identical output.
No claim of exactness is made for the TradingView reference: the comparison
must be run against the Pine script's own signal list (see
``backend/tests/test_bigbeluga.py``).
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass

from ..core.types import Bar
from ..core.visuals import rgba
from .base import BaseIndicator, IndicatorContext

DARKEN = 0.7


@dataclass
class _Line:
    seq: int
    direction: int
    t0: int
    t1: int
    v: float
    label: str
    dash: bool = True
    dotted: bool = False
    wid: str = ""


class BigBelugaSMC(BaseIndicator):
    id = "bigbeluga"
    name = "BigBeluga Smart Money Concepts"
    version = "1.0.0"
    description = ("BigBeluga Smart Money Concepts 1.0.0 (MPL-2.0, (c) BigBeluga) — "
                   "BOS/CHoCH, swings, structure sweeps, order blocks, FVG, candle colouring.")
    category = "structure"
    candle_priority = 80
    PARAMS = {
        "logic": {"default": "adjusted", "type": "select", "label": "Point logic",
                  "options": [["adjusted", "Adjusted Points"], ["extreme", "Extreme Points"]]},
        "pivot_length": {"default": 5, "type": "number", "label": "Structure pivot length", "min": 2, "max": 100, "step": 1},
        "structure_limit": {"default": 100, "type": "number", "label": "Last structures drawn", "min": 10, "max": 200, "step": 1},
        "sweeps": {"default": True, "type": "bool", "label": "Structure sweeps (x)"},
        "bubbles": {"default": True, "type": "bool", "label": "Structure bubbles"},
        "swing_labels": {"default": True, "type": "bool", "label": "Swing labels (HH / LH / HL / LL)"},
        "swing_last": {"default": 12, "type": "number", "label": "Last swings drawn per side",
                       "min": 1, "max": 100, "step": 1},
        "color_candles": {"default": False, "type": "bool", "label": "Candle colouring"},
        "bull_color": {"default": "#089981", "type": "color", "label": "Bullish colour"},
        "bear_color": {"default": "#f23645", "type": "color", "label": "Bearish colour"},
        "show_ob": {"default": True, "type": "bool", "label": "Order blocks"},
        "ob_last": {"default": 5, "type": "number", "label": "Last OB per direction", "min": 0, "max": 50, "step": 1},
        "ob_mode": {"default": "length", "type": "select", "label": "OB construction",
                    "options": [["length", "Length"], ["full", "Full"]]},
        "ob_length": {"default": 5, "type": "number", "label": "OB length (ATR)", "min": 1, "max": 50, "step": 1},
        "ob_mitigation": {"default": "close", "type": "select", "label": "OB mitigation",
                          "options": [["close", "Close"], ["wick", "Wick"], ["avg", "Avg"]]},
        "ob_breakers": {"default": False, "type": "bool", "label": "OB breakers"},
        "ob_overlap": {"default": True, "type": "bool", "label": "Hide overlapping OB"},
        "ob_midline": {"default": True, "type": "bool", "label": "OB midline"},
        "show_fvg": {"default": False, "type": "bool", "label": "Fair value gaps"},
        "fvg_last": {"default": 5, "type": "number", "label": "Last FVG per direction", "min": 0, "max": 50, "step": 1},
        "fvg_mode": {"default": "fvg", "type": "select", "label": "FVG mode",
                     "options": [["fvg", "FVG"], ["breakers", "Breakers"]]},
        "fvg_threshold": {"default": 0.0, "type": "number", "label": "FVG threshold (ATR)", "min": 0, "max": 2, "step": 0.1},
        "fvg_mitigation": {"default": "close", "type": "select", "label": "FVG mitigation",
                           "options": [["close", "Close"], ["wick", "Wick"], ["avg", "Avg"]]},
        "fvg_overlap": {"default": True, "type": "bool", "label": "Hide overlapping FVG"},
    }

    # ── setup ────────────────────────────────────────────────────────────
    def _reset(self) -> None:
        self.length = max(2, int(self.params["pivot_length"]))
        self.highs: list[float] = []
        self.lows: list[float] = []
        self.opens: list[float] = []
        self.closes: list[float] = []
        self.ts: list[int] = []
        self.atr: list[float] = []
        self._tr_prev: float | None = None
        self._atr_val: float | None = None
        limit = int(self.params["structure_limit"]) + 1
        self.lines: dict[int, deque[_Line]] = {1: deque(maxlen=limit), -1: deque(maxlen=limit)}
        self.pivots: dict[int, int | None] = {1: None, -1: None}
        self.trend = 0
        self.loc = 0
        self.temp = 0
        self.bos: float | None = None
        self.main = 0.0
        self.up = 0.0
        self.down = 0.0
        self.last_bos = False
        self._seq = 0
        self.i = -1
        self.obs: list[dict] = []
        self.fvgs: list[dict] = []
        self._ob_seq = 0
        self._fvg_seq = 0
        self._seeded = False
        # swing labelling state (independent from the structure pivots)
        self._swing_seq = 0
        self._last_swing_high: float | None = None
        self._last_swing_low: float | None = None
        self._swing_ids: dict[int, deque[str]] = {
            1: deque(maxlen=max(1, int(self.params["swing_last"]))),
            -1: deque(maxlen=max(1, int(self.params["swing_last"]))),
        }

    # ── helpers ──────────────────────────────────────────────────────────
    @property
    def _edge(self) -> dict[int, list[float]]:
        return {1: self.highs, -1: self.lows}

    def _palette(self, d: int) -> str:
        return self.params["bull_color"] if d == 1 else self.params["bear_color"]

    def _dark(self, col: str) -> str:
        h = col.lstrip("#")
        f = DARKEN
        return "#" + "".join(f"{int(int(h[k:k+2], 16) * f):02x}" for k in (0, 2, 4))

    def _start(self, d: int, anchor: int, value: float, label: str) -> None:
        self._seq += 1
        ln = _Line(self._seq, d, self.ts[anchor], self.ts[self.i], value, label)
        ln.wid = f"bb:struct:{ln.seq}"
        self.lines[d].append(ln)
        self._draw_line(ln)

    def _swept(self, d: int) -> None:
        ln = self.lines[d][-1]
        label = ln.label
        ln.t1 = self.ts[self.i]
        ln.label = "x"
        ln.dash = False
        ln.dotted = True
        self._draw_line(ln)
        self._start(d, self.i, self._edge[d][self.i], label)
        self.emit("sweep", Bar(self.ts[self.i], 0, 0, 0, self.closes[self.i], 0),
                  direction="bullish" if d == 1 else "bearish",
                  level=self._edge[d][self.i], structureLabel=label)

    def _find(self, d: int, origin: int, ob: bool = False) -> int:
        first = origin + int(self.i - origin > 1)
        values = self._edge[d]
        k = max(range(first, self.i + 1), key=lambda j: d * values[j])
        if ob and k and d * (values[k - 1] - values[k]) > 0:
            k -= 1
        return k

    def _block(self, d: int, previous_loc: int) -> None:
        if self.params["show_ob"]:
            self._make_ob(d, self._find(-d, previous_loc, True))

    # ── per bar ──────────────────────────────────────────────────────────
    def on_bar(self, bar: Bar, context: IndicatorContext | None = None) -> None:
        self.i += 1
        i = self.i
        self.highs.append(bar.h); self.lows.append(bar.l)
        self.opens.append(bar.o); self.closes.append(bar.c); self.ts.append(bar.t)
        self._update_atr(bar)
        if not self._seeded:
            self.up, self.down = bar.h, bar.l
            for d in (1, -1):
                self._start(d, 0, self._edge[d][0], "CHoCH")
            self._seeded = True

        previous_loc = self.loc
        close = bar.c
        cross = 1 if bar.h > self.up else (-1 if bar.l < self.down else 0)
        if cross:
            self.up, self.down = bar.h, bar.l

        self._pivot_update(i)
        self._swing_update(i)

        if not self.trend:
            bottom = self.lines[-1][-1].v
            top = self.lines[1][-1].v
            if self.params["sweeps"] and bar.l <= bottom <= close:
                self._swept(-1)
            elif self.params["sweeps"] and bar.h >= top >= close:
                self._swept(1)
            elif close <= bottom or close >= top:
                self.trend = -1 if close <= bottom else 1
                ln = self.lines[self.trend][-1]
                ln.t1 = bar.t
                ln.dash = False
                self._draw_line(ln)
                self._block(-self.trend, previous_loc)
                self.loc = self.temp = i
                self.main = self._edge[self.trend][i]

        if self.trend:
            d = self.trend
            if d * (self._edge[d][i] - self.main) >= 0:
                self.main, self.temp = self._edge[d][i], i
            opposite = self.lines[-d][-1]
            pivot = self.pivots[-d]
            adjust = self.bos is not None or d == 1
            if (self.bos is None and cross == -d and i
                    and d * (self.closes[i - 1] - self.opens[i - 1]) < 0
                    and d * (bar.c - bar.o) < 0):
                self.bos, self.loc = self.main, self.temp
                self._start(d, self.loc, self.main, "BOS")
            if (adjust and self.bos is not None and i % self.length == 0
                    and pivot is not None
                    and d * (self._edge[-d][pivot] - opposite.v) > 0):
                self.loc = self.temp = pivot
                opposite.t0 = self.ts[pivot]
                opposite.v = self._edge[-d][pivot]
                self._draw_line(opposite)
            opposite.t1 = bar.t
            self._draw_line(opposite)
            if self.bos is not None:
                current = self.lines[d][-1]
                current.t1 = bar.t
                if (self.params["sweeps"] and d * (self._edge[d][i] - self.bos) >= 0
                        and d * (close - self.bos) <= 0):
                    self._swept(d)
                    self.bos = self._edge[d][i]
                elif d * (close - self.bos) >= 0:
                    current.dash = False
                    self.last_bos = True
                    self._draw_line(current)
                    self._block(d, previous_loc)
                    self.loc = self._find(-d, self.loc)
                    opposite.t0 = self.ts[self.loc]
                    opposite.v = self._edge[-d][self.loc]
                    self._draw_line(opposite)
                    self.bos = None
            level = opposite.v
            if (self.params["sweeps"] and d * (self._edge[-d][i] - level) <= 0
                    and d * (close - level) >= 0):
                self._swept(-d)
            elif d * (close - level) <= 0:
                opposite.label = "CHoCH"
                opposite.dash = False
                self.last_bos = False
                self._draw_line(opposite)
                self._block(-d, previous_loc)
                if self.bos is None:
                    self._start(d, self.temp, self._edge[d][self._find(d, self.loc)], "CHoCH")
                else:
                    ln = self.lines[d][-1]
                    ln.label = "CHoCH"
                    ln.t1 = bar.t
                    ln.v = self.bos
                    self._draw_line(ln)
                self.trend, self.bos = -d, None
                self.main = self._edge[self.trend][i]
                self.loc = self.temp = i

        if self.params["color_candles"]:
            d = self.trend or -1
            col = self._palette(d) if self.last_bos else self._dark(self._palette(d))
            self.set_candle_color(bar, col)

        self._manage_blocks(bar)
        self._manage_fvgs(bar)
        self._create_fvg(bar)

    # ── pivots (Adjusted Points mode) ────────────────────────────────────
    def _pivot_update(self, i: int) -> None:
        if self.params["logic"] != "adjusted":
            return
        j = i - self.length
        for d, values in self._edge.items():
            if j >= self.length:
                extreme = max if d == 1 else min
                window_left = values[j - self.length:j]
                window_right = values[j + 1:i + 1]
                if window_left and window_right:
                    if (d * values[j] >= d * extreme(window_left)
                            and d * values[j] > d * extreme(window_right)):
                        self.pivots[d] = j
            p = self.pivots[d]
            if p is not None and d * (values[i] - values[p]) > 0:
                self.pivots[d] = None

    # ── swings (HH / LH / HL / LL) ───────────────────────────────────────
    def _swing_update(self, i: int) -> None:
        """Label each confirmed swing high/low against the previous one.

        A pivot at ``j = i - length`` is only confirmed on bar ``i`` (the right
        window must be complete), so its label is published with
        ``available_at = ts[i]``: no look-ahead.
        """
        if not self.params["swing_labels"]:
            return
        j = i - self.length
        if j < self.length:
            return
        for d, values in ((1, self.highs), (-1, self.lows)):
            left = values[j - self.length:j]
            right = values[j + 1:i + 1]
            if not left or not right:
                continue
            ext = max if d == 1 else min
            if d * values[j] < d * ext(left) or d * values[j] <= d * ext(right):
                continue
            v = values[j]
            if d == 1:
                ref = self._last_swing_high
                label = "LH" if ref is not None and v <= ref else "HH"
                self._last_swing_high = v
            else:
                ref = self._last_swing_low
                label = "HL" if ref is not None and v >= ref else "LL"
                self._last_swing_low = v
            self._draw_swing(d, j, label)

    def _draw_swing(self, d: int, j: int, label: str) -> None:
        self._swing_seq += 1
        wid = f"bb:swing:{self._swing_seq}"
        # HH / HL are bullish, LH / LL bearish
        col = self._palette(1 if label in ("HH", "HL") else -1)
        self.put_visual(self.make_visual(
            "label", wid, start=self.ts[j], end=self.ts[j],
            available_at=self.ts[self.i], status="complete",
            price=self.highs[j] if d == 1 else self.lows[j],
            text=label, position="top" if d == 1 else "below",
            style={"color": col, "backgroundColor": rgba(col, 0.22),
                   "borderColor": rgba(col, 0.75), "fontSize": 10, "bold": True},
            swing=label, side="high" if d == 1 else "low", pivotTime=self.ts[j],
        ))
        keep = self._swing_ids[d]
        # only the most recent swings stay on the chart: drop the older labels
        if keep.maxlen is not None and len(keep) == keep.maxlen:
            self.visuals.pop(keep[0], None)
        keep.append(wid)

    # ── ATR ──────────────────────────────────────────────────────────────
    def _update_atr(self, bar: Bar) -> None:
        if self._tr_prev is None:
            self._tr_prev = bar.c
            self.atr.append(float("nan"))
            return
        tr = max(bar.h - bar.l, abs(bar.h - self._tr_prev), abs(bar.l - self._tr_prev))
        self._tr_prev = bar.c
        self._atr_val = tr if self._atr_val is None else (self._atr_val * 13 + tr) / 14
        self.atr.append(self._atr_val)

    # ── drawing ──────────────────────────────────────────────────────────
    def _draw_line(self, ln: _Line) -> None:
        col = self._palette(ln.direction)
        self.put_visual(self.make_visual(
            "trendLine", ln.wid, start=ln.t0, end=ln.t1, available_at=ln.t0,
            status="active", startPrice=ln.v, endPrice=ln.v, text=ln.label,
            style={"color": col, "lineWidth": 1,
                   "lineStyle": 3 if ln.dotted else (2 if ln.dash else 0)},
            label=ln.label if self.params["bubbles"] else None,
        ))

    def _make_ob(self, direction: int, k: int) -> None:
        if k < 0:
            return
        a_high, a_low = self.highs[k], self.lows[k]
        scale = float("nan")
        if not (self.atr[k] != self.atr[k]):
            scale = self.atr[k] * max(1, int(self.params["ob_length"])) / 5
        length_mode = self.params["ob_mode"] == "length"
        if direction == 1 and length_mode and scale == scale:
            top = min(a_high, a_low + scale)
        else:
            top = a_high
        if direction == -1 and length_mode and scale == scale:
            bottom = max(a_low, a_high - scale)
        else:
            bottom = a_low
        if top <= bottom:
            return
        self._ob_seq += 1
        ob = {"id": self._ob_seq, "top": top, "bottom": bottom, "avg": (top + bottom) / 2,
              "t0": self.ts[k], "direction": direction, "born": self.ts[self.i],
              "breaker": None, "alive": True}
        self.obs.insert(0, ob)
        self.emit("order_block", Bar(self.ts[self.i], 0, 0, 0, self.closes[self.i], 0),
                  direction="bullish" if direction == 1 else "bearish", level=ob["avg"],
                  top=top, bottom=bottom, originTime=self.ts[k])
        self._draw_ob(ob)

    def _draw_ob(self, ob: dict) -> None:
        d = ob["direction"]
        col = self._palette(d)
        wid = f"bb:ob:{ob['id']}"
        if not ob["alive"]:
            self.visuals.pop(wid, None)
            return
        self.put_visual(self.make_visual(
            "rectangle", wid, start=ob["t0"], end=None, available_at=ob["born"],
            status="active" if ob["breaker"] is None else "mitigated",
            top=ob["top"], bottom=ob["bottom"], direction="bullish" if d == 1 else "bearish",
            extendRight=True,
            style={"fillColor": rgba(col, 0.10 if ob["breaker"] is None else 0.04),
                   "borderColor": rgba(col, 0.7), "borderWidth": 1},
            label="OB" if ob["breaker"] is None else "Breaker",
        ))
        if self.params["ob_midline"]:
            self.put_visual(self.make_visual(
                "horizontalLine", f"{wid}:mid", start=ob["t0"], end=None,
                available_at=ob["born"], status="active", price=ob["avg"],
                extendRight=True,
                style={"color": rgba(col, 0.45), "lineWidth": 1, "lineStyle": 2},
            ))

    def _manage_blocks(self, bar: Bar) -> None:
        mode = self.params["ob_mitigation"]
        for ob in list(self.obs):
            if not ob["alive"] or ob["t0"] == bar.t:
                continue
            d = ob["direction"]
            boundary = ob["avg"] if mode == "avg" else (ob["bottom"] if d == 1 else ob["top"])
            if ob["breaker"] is None and _hit(bar, mode, boundary, d == -1):
                if self.params["ob_breakers"]:
                    ob["breaker"] = bar.t
                    self._draw_ob(ob)
                    self.emit("breaker_block", bar, direction="bullish" if d == 1 else "bearish",
                              level=ob["avg"], top=ob["top"], bottom=ob["bottom"])
                else:
                    ob["alive"] = False
                    self._draw_ob(ob)
            elif ob["breaker"] is not None and _hit(bar, mode, ob["top"] if d == 1 else ob["bottom"], d == 1):
                ob["alive"] = False
                self._draw_ob(ob)
        self._trim(self.obs, "ob")

    # ── FVG ──────────────────────────────────────────────────────────────
    def _create_fvg(self, bar: Bar) -> None:
        if not self.params["show_fvg"] or self.i < 2:
            return
        mid = self.i - 1
        if self.atr[mid] != self.atr[mid]:
            return
        threshold = self.atr[mid] * float(self.params["fvg_threshold"])
        prev2_high, prev2_low = self.highs[mid - 1], self.lows[mid - 1]
        if bar.l > prev2_high and self.closes[mid] > self.lows[mid] + threshold:
            self._add_fvg(1, top=bar.l, bottom=prev2_high, t0=self.ts[mid - 1], bar=bar)
        elif prev2_low > bar.h and self.closes[mid] < self.highs[mid] - threshold:
            self._add_fvg(-1, top=prev2_low, bottom=bar.h, t0=self.ts[mid - 1], bar=bar)

    def _add_fvg(self, direction: int, top: float, bottom: float, t0: int, bar: Bar) -> None:
        self._fvg_seq += 1
        f = {"id": self._fvg_seq, "top": top, "bottom": bottom, "t0": t0,
             "direction": direction, "born": bar.t, "breaker": None, "alive": True}
        self.fvgs.insert(0, f)
        self.emit("fvg", bar, direction="bullish" if direction == 1 else "bearish",
                  level=(top + bottom) / 2, top=top, bottom=bottom, originTime=t0)

    def _manage_fvgs(self, bar: Bar) -> None:
        if not self.params["show_fvg"]:
            return
        mode = self.params["fvg_mitigation"]
        for f in list(self.fvgs):
            if not f["alive"] or f["born"] == bar.t:
                continue
            d = f["direction"]
            boundary = (f["top"] + f["bottom"]) / 2 if mode == "avg" else (f["bottom"] if d == 1 else f["top"])
            if f["breaker"] is None and _hit(bar, mode, boundary, d == -1):
                if self.params["fvg_mode"] == "breakers":
                    f["breaker"] = bar.t
                else:
                    f["alive"] = False
            elif f["breaker"] is not None and _hit(bar, mode, f["top"] if d == 1 else f["bottom"], d == 1):
                f["alive"] = False
        self._trim(self.fvgs, "fvg")

    # ── selection / trimming ─────────────────────────────────────────────
    def _trim(self, items: list[dict], kind: str) -> None:
        limit = int(self.params["ob_last" if kind == "ob" else "fvg_last"])
        if limit <= 0:
            return
        alive = [x for x in items if x["alive"]]
        if len(alive) <= limit * 2:
            return
        keep = set()
        per_dir = {1: 0, -1: 0}
        for x in alive:
            d = x["direction"]
            if per_dir[d] >= limit:
                continue
            if self.params["ob_overlap" if kind == "ob" else "fvg_overlap"]:
                if any(_overlap(x, y) for y in items if y["alive"] and y["id"] in keep):
                    continue
            keep.add(x["id"])
            per_dir[d] += 1
        for x in items:
            if x["alive"] and x["id"] not in keep:
                x["alive"] = False
        for x in items:
            if not x["alive"]:
                self.visuals.pop(f"bb:{kind}:{x['id']}", None)
                self.visuals.pop(f"bb:{kind}:{x['id']}:mid", None)

    # ── state ────────────────────────────────────────────────────────────
    def get_state(self) -> dict:
        return {
            "trend": "bullish" if self.trend == 1 else "bearish" if self.trend == -1 else "neutral",
            "bos": self.bos,
            "lastBos": self.last_bos,
            "lines": [{**ln.__dict__} for d in self.lines for ln in self.lines[d]],
            "orderBlocks": [o for o in self.obs if o["alive"]][:10],
            "fvgs": [f for f in self.fvgs if f["alive"]][:10],
        }


def _hit(bar: Bar, mode: str, level: float, above: bool) -> bool:
    if mode == "close":
        value = max(bar.o, bar.c) if above else min(bar.o, bar.c)
    elif mode == "avg":
        value = (bar.h + bar.l) / 2
    else:
        value = bar.h if above else bar.l
    return value > level if above else value < level


def _overlap(a: dict, b: dict) -> bool:
    return a["bottom"] < b["top"] and b["bottom"] < a["top"]

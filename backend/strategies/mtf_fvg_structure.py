"""Multi-timeframe FVG + market structure (M5 FVG zones, M1 CHoCH/BOS entry).

Everything is read from *closed* candles only:

* the ``fvg`` indicator on the **5 minute** timeframe publishes a zone at the
  close of its third candle (``available_at + 300``);
* the ``market_structure`` indicator on the **1 minute** timeframe publishes
  CHoCH / BOS only once the pivot that confirms them is closed;
* the entry is a market order (filled at the next M1 open) or a limit order
  inside the first M1 FVG printed by the confirmation move.

The 16 studied configurations are the 4 FVG selections × 2 entry methods ×
2 invalidation modes.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..core.types import Bar
from ..core.tz import NY, parse_hhmm
from ..core.visuals import rgba
from .base import BEAR, BULL, BaseStrategy, StrategyContext

BULL_COLOR = "#089981"
BEAR_COLOR = "#f23645"
MERGED_COLOR = "#7c3aed"

INDICATORS: dict[str, dict] = {
    "fvg": {"id": "fvg", "timeframe": "5m",
            "params": {"min_atr": 0.0, "mitigation": "wick", "inverse": False,
                       "max_zones": 60, "show_midline": False}},
    "fvg1": {"id": "fvg", "timeframe": "1m",
             "params": {"min_atr": 0.0, "mitigation": "wick", "inverse": False,
                        "max_zones": 12, "show_midline": False}},
    "structure": {"id": "market_structure", "timeframe": "1m",
                  "params": {"swing_length": 3}},
}
_DEFAULT_INDICATORS = {k: dict(v) for k, v in INDICATORS.items()}


@dataclass
class Zone:
    zid: int
    direction: str
    top: float
    bottom: float
    created_at: int
    ready_at: int                 # close of the 3rd candle = when it is usable
    c3_high: float = 0.0          # 3rd candle extremes (invalidation mode B)
    c3_low: float = 0.0
    touched: bool = False
    touched_at: int | None = None
    invalid: bool = False
    setup_open: bool = False
    trades: int = 0


@dataclass
class Setup:
    direction: str
    zones: list[int]
    touch_at: int
    bias: str
    order_id: int | None = None
    choch_at: int | None = None
    choch_kind: str = ""
    limit_price: float | None = None
    stop: float | None = None
    tp: float | None = None
    done: bool = False


class MtfFvgStructure(BaseStrategy):
    id = "mtf_fvg_structure"
    name = "MTF FVG (M5) + structure (M1)"
    version = "1.0.0"
    description = ("5-minute FVG as the zone and the bias, 1-minute CHoCH / BOS "
                   "as the trigger. Four FVG selection modes, two entry methods "
                   "and two invalidation modes.")
    INDICATORS = INDICATORS

    PARAMS = {
        "fvg_timeframe": {"default": "5m", "type": "select", "label": "FVG timeframe",
                          "options": [["5m", "5m"], ["15m", "15m"]]},
        "structure_timeframe": {"default": "1m", "type": "select", "label": "Structure timeframe",
                                "options": [["1m", "1m"], ["5m", "5m"]]},
        "trade_start": {"default": "09:30", "type": "time", "label": "Trading start (NY)"},
        "trade_end": {"default": "16:00", "type": "time", "label": "Trading end (NY)"},
        "fvg_mode": {"default": "first", "type": "select", "label": "FVG selection",
                     "options": [["first", "First touched"], ["deepest", "Deepest"],
                                 ["independent", "Independent"], ["merged", "Merged zone"]]},
        "entry_method": {"default": "direct", "type": "select", "label": "Entry method",
                         "options": [["direct", "Direct confirmation"], ["fvg_limit", "M1 FVG limit"]]},
        "invalidation": {"default": "opposite", "type": "select", "label": "Invalidation mode",
                         "options": [["opposite", "Opposite FVG"],
                                     ["opposite_c3", "Opposite FVG + 3rd candle liquidity"]]},
        "limit_level": {"default": "mid", "type": "select", "label": "Limit entry level",
                        "options": [["proximal", "Proximal"], ["mid", "50% equilibrium"],
                                    ["distal", "Distal"]]},
        "swing_length": {"default": 3, "type": "number", "label": "M1 swing length",
                         "min": 1, "max": 20, "step": 1},
        "sl_buffer_ticks": {"default": 0, "type": "number", "label": "Stop buffer (ticks)",
                            "min": 0, "max": 200, "step": 1},
        "tp2_r": {"default": 2.0, "type": "number", "label": "TP2 (R multiple)",
                  "min": 0.5, "max": 5.0, "step": 0.1},
        "limit_expiry_bars": {"default": 60, "type": "number",
                              "label": "Cancel an unfilled limit after N M1 bars",
                              "min": 1, "max": 240, "step": 1},
    }

    def __init__(self, **params: Any):
        super().__init__(**params)
        base = _DEFAULT_INDICATORS
        decl = {
            "fvg": {**base["fvg"], "timeframe": self.params["fvg_timeframe"]},
            "fvg1": {**base["fvg1"], "timeframe": self.params["structure_timeframe"]},
            "structure": {**base["structure"],
                          "timeframe": self.params["structure_timeframe"]},
        }
        type(self).INDICATORS = decl

    # ── lifecycle ────────────────────────────────────────────────────────
    def initialize(self, context: StrategyContext) -> None:
        super().initialize(context)
        self.zones: dict[int, Zone] = {}
        self._last_zid = 0
        self.bias: str = "NEUTRAL"
        self.setup: Setup | None = None
        self.sequence: list[int] = []          # zones of the current bias run
        self._m1: list[tuple[int, float, float, float, float]] = []   # last M1 bars
        self.stats = {"invalidated": 0, "cancelled": 0, "touched": 0, "confirmed": 0,
                      "limit_placed": 0, "limit_filled": 0, "limit_expired": 0}

    # ── per bar ──────────────────────────────────────────────────────────
    def on_bar(self, bar: Bar, context: StrategyContext) -> None:
        ctx = context
        self._m1.append((bar.t, bar.o, bar.h, bar.l, bar.c))
        if len(self._m1) > 12:
            self._m1.pop(0)
        self._sync_zones(bar, ctx)
        self._invalidate(bar, ctx)
        self._retest(bar, ctx)
        self._confirm(bar, ctx)
        self._place_or_fill(bar, ctx)

    # ── helpers ──────────────────────────────────────────────────────────
    def _minutes(self, bar: Bar) -> int:
        local = bar.t + NY.offset(bar.t)
        return int((local % 86400) // 60)

    def _in_hours(self, bar: Bar) -> bool:
        m = self._minutes(bar)
        a = parse_hhmm(str(self.params["trade_start"]))
        b = parse_hhmm(str(self.params["trade_end"]))
        return a <= m < b

    def _bucket_ohlc(self, bucket_start: int) -> tuple[float, float]:
        """High and low of the M5 (or M15) candle starting at ``bucket_start``."""
        highs = [h for (t, _o, h, _l, _c) in self._m1 if bucket_start <= t < bucket_start + 300]
        lows = [l for (t, _o, _h, l, _c) in self._m1 if bucket_start <= t < bucket_start + 300]
        if not highs:
            return 0.0, 0.0
        return max(highs), min(lows)

    # ── zones, bias ──────────────────────────────────────────────────────
    def _sync_zones(self, bar: Bar, ctx: StrategyContext) -> None:
        fvg = ctx.indicator("fvg")
        secs = 300 if self.params["fvg_timeframe"] == "5m" else 900
        for z in reversed(getattr(fvg, "zones", [])):
            if z.zid <= self._last_zid:
                break
            ready = z.available_at + secs
            hi, lo = self._bucket_ohlc(z.available_at)
            zone = Zone(zid=z.zid, direction=z.direction, top=z.top, bottom=z.bottom,
                        created_at=z.start_time, ready_at=ready, c3_high=hi, c3_low=lo)
            self.zones[z.zid] = zone
            self._on_new_zone(zone, bar, ctx)
        zones = getattr(fvg, "zones", [])
        if zones:
            self._last_zid = max(self._last_zid, max(z.zid for z in zones[-2:]))

    def _on_new_zone(self, zone: Zone, bar: Bar, ctx: StrategyContext) -> None:
        if zone.direction != self.bias:
            # a new opposite FVG: the previous bias and its pending setup die
            if self.bias != "NEUTRAL":
                self._cancel_setup(ctx, "opposite FVG confirmed")
            self.bias = zone.direction
            self.sequence = [zone.zid]
            ctx.annotate("label", f"mtffvg:bias:{zone.zid}", startTime=bar.t, endTime=bar.t,
                         availableAt=bar.t, price=zone.top, position="top",
                         text=f"bias {self.bias.upper()}",
                         style={"color": BULL_COLOR if self.bias == BULL else BEAR_COLOR,
                                "backgroundColor": "rgba(255,255,255,0.90)", "fontSize": 10})
        else:
            self.sequence.append(zone.zid)
        self._draw_zone(zone, bar)

    def _draw_zone(self, zone: Zone, bar: Bar, merged: bool = False) -> None:
        ctx = self.ctx
        if ctx is None:
            return
        col = MERGED_COLOR if merged else (BULL_COLOR if zone.direction == BULL else BEAR_COLOR)
        ctx.annotate("rectangle", f"mtffvg:z:{zone.zid}",
                     startTime=zone.created_at, endTime=zone.ready_at,
                     availableAt=zone.ready_at,
                     status="invalidated" if zone.invalid else "active",
                     top=zone.top, bottom=zone.bottom, direction=zone.direction,
                     extendRight=False, label="FVG 5m" if not merged else "merged",
                     style={"fillColor": rgba(col, 0.13 if not zone.invalid else 0.05),
                            "borderColor": rgba(col, 0.5), "borderWidth": 1,
                            "borderSides": "tb"})

    def _active_sequence(self) -> list[Zone]:
        return [self.zones[i] for i in self.sequence
                if i in self.zones and not self.zones[i].invalid]

    # ── invalidation ─────────────────────────────────────────────────────
    def _invalidate(self, bar: Bar, ctx: StrategyContext) -> None:
        if self.params["invalidation"] != "opposite_c3":
            return
        for zone in self._active_sequence():
            if bar.t < zone.ready_at:
                continue
            if zone.direction == BULL and zone.c3_high and bar.h >= zone.c3_high:
                zone.invalid = True
            elif zone.direction == BEAR and zone.c3_low and bar.l <= zone.c3_low:
                zone.invalid = True
            else:
                continue
            self.stats["invalidated"] += 1
            self._draw_zone(zone, bar)
            if self.setup is not None and zone.zid in self.setup.zones:
                remaining = [z for z in self.setup.zones if z in self.zones
                             and not self.zones[z].invalid]
                if not remaining:
                    self._cancel_setup(ctx, "third candle liquidity taken")

    # ── retest ───────────────────────────────────────────────────────────
    def _candidates(self) -> list[Zone]:
        zones = self._active_sequence()
        if not zones:
            return []
        mode = str(self.params["fvg_mode"])
        if mode == "deepest":
            key = (lambda z: z.bottom) if self.bias == BULL else (lambda z: -z.top)
            return [min(zones, key=key)]
        if mode == "merged":
            return zones                     # handled as one zone below
        return zones                         # first / independent

    def _retest(self, bar: Bar, ctx: StrategyContext) -> None:
        if not self._in_hours(bar) or self.bias == "NEUTRAL":
            return
        if self.setup is not None or self._position_busy(ctx):
            return
        zones = self._candidates()
        if not zones:
            return
        mode = str(self.params["fvg_mode"])
        if mode == "merged":
            top = max(z.top for z in zones)
            bottom = min(z.bottom for z in zones)
            touched = bar.l <= top and bar.h >= bottom
            ids = [z.zid for z in zones]
        else:
            hit = [z for z in zones
                   if bar.t >= z.ready_at and bar.l <= z.top and bar.h >= z.bottom
                   and not z.touched]
            if not hit:
                return
            if mode == "first":
                hit.sort(key=lambda z: (z.created_at, z.zid))
                # the first touch consumes the whole sequence
                for z in zones:
                    z.touched = True
            ids = [z.zid for z in hit] if mode == "independent" else [hit[0].zid]
            touched = True
        if not touched:
            return
        for zid in ids:
            self.zones[zid].touched = True
            self.zones[zid].touched_at = bar.t
        self.stats["touched"] += 1
        self.setup = Setup(direction=self.bias, zones=ids, touch_at=bar.t, bias=self.bias)
        ctx.annotate("label", f"mtffvg:touch:{bar.t}", startTime=bar.t, endTime=bar.t,
                     availableAt=bar.t, price=bar.c, position="below" if self.bias == BULL else "top",
                     text="retest", style={"color": "#f0b90b", "fontSize": 9})

    # ── confirmation ─────────────────────────────────────────────────────
    def _confirm(self, bar: Bar, ctx: StrategyContext) -> None:
        setup = self.setup
        if setup is None or setup.done:
            return
        st = ctx.indicator("structure")
        rec = None
        for cand in (getattr(st, "last_choch", None), getattr(st, "last_bos", None)):
            if cand and cand.get("time") == bar.t:
                if rec is None or cand["time"] >= rec["time"]:
                    rec = cand
        if rec is None or rec.get("direction") != setup.direction or bar.t <= setup.touch_at:
            return
        self.stats["confirmed"] += 1
        setup.choch_at = bar.t
        setup.choch_kind = str(rec.get("type") or "choch")
        setup.stop_ref = rec.get("stopReference")

    # ── entry ────────────────────────────────────────────────────────────
    def _position_busy(self, ctx: StrategyContext) -> bool:
        eng = ctx.engine
        if getattr(eng, "positions", None):
            return True
        return bool(getattr(eng, "pending", None))

    def _place_or_fill(self, bar: Bar, ctx: StrategyContext) -> None:
        setup = self.setup
        if setup is None or setup.done or setup.choch_at is None:
            return
        if not self._in_hours(bar):
            self._cancel_setup(ctx, "outside trading hours")
            return
        if self._position_busy(ctx):
            if setup.order_id is not None:
                # a pending limit that could not fill in time
                if bar.t - setup.choch_at > int(self.params["limit_expiry_bars"]) * 60:
                    self._cancel_setup(ctx, "limit not filled")
            return
        spec = ctx.engine.spec
        buffer = float(self.params["sl_buffer_ticks"]) * spec.tick_size
        ref = setup.stop_ref
        if ref is None:
            self._cancel_setup(ctx, "no structural stop")
            return
        direction = setup.direction
        method = str(self.params["entry_method"])
        if method == "fvg_limit":
            zone = self._first_m1_fvg(ctx, direction, setup.choch_at, bar.t)
            if zone is None:
                if bar.t - setup.choch_at > int(self.params["limit_expiry_bars"]) * 60:
                    self._cancel_setup(ctx, "no M1 FVG to limit into")
                return
            level = str(self.params["limit_level"])
            if level == "proximal":
                px = zone.bottom if direction == BULL else zone.top
            elif level == "distal":
                px = zone.top if direction == BULL else zone.bottom
            else:
                px = (zone.top + zone.bottom) / 2.0
            stop = float(ref) - buffer if direction == BULL else float(ref) + buffer
            risk = (px - stop) if direction == BULL else (stop - px)
            if risk <= 0:
                self._cancel_setup(ctx, "limit entry on the wrong side of the stop")
                return
            tp = px + float(self.params["tp2_r"]) * risk if direction == BULL else px - float(self.params["tp2_r"]) * risk
            meta = {**self._meta(setup, "fvg_limit"), "limitPrice": px,
                    "m1Fvg": {"top": zone.top, "bottom": zone.bottom}}
            order = (ctx.buy_limit(px, 2.0, stop_loss=stop, take_profit=tp,
                                   reason="mtf_fvg_structure", tag=f"z{setup.zones[0]}", meta=meta)
                     if direction == BULL else
                     ctx.sell_limit(px, 2.0, stop_loss=stop, take_profit=tp,
                                    reason="mtf_fvg_structure", tag=f"z{setup.zones[0]}", meta=meta))
            setup.order_id = getattr(order, "id", None)
            setup.limit_price = px
            setup.done = True
            self.stats["limit_placed"] += 1
            ctx.annotate("horizontalLine", f"mtffvg:limit:{bar.t}", startTime=bar.t, endTime=None,
                         availableAt=bar.t, price=px, extendRight=True, status="active",
                         label="limit", style={"color": "#f0b90b", "lineWidth": 1, "lineStyle": 2})
            return

        entry = bar.c
        stop = float(ref) - buffer if direction == BULL else float(ref) + buffer
        risk = (entry - stop) if direction == BULL else (stop - entry)
        if risk <= 0:
            self._cancel_setup(ctx, "stop on the wrong side")
            return
        tp = entry + float(self.params["tp2_r"]) * risk if direction == BULL else entry - float(self.params["tp2_r"]) * risk
        meta = self._meta(setup, "direct")
        if direction == BULL:
            ctx.buy(2.0, stop_loss=stop, take_profit=tp, reason="mtf_fvg_structure",
                    tag=f"z{setup.zones[0]}", meta=meta)
        else:
            ctx.sell(2.0, stop_loss=stop, take_profit=tp, reason="mtf_fvg_structure",
                     tag=f"z{setup.zones[0]}", meta=meta)
        setup.done = True
        for zid in setup.zones:
            self.zones[zid].trades += 1
        ctx.note("entry", direction=direction, price=entry, stop=stop, tp=tp,
                 fvg=setup.zones[0], confirm=setup.choch_kind)

    def _meta(self, setup: Setup, method: str) -> dict:
        z = self.zones.get(setup.zones[0])
        return {
            "config": f"{self.params['fvg_mode']}/{method}/{self.params['invalidation']}",
            "entryMethod": method,
            "fvgId": setup.zones[0],
            "fvgZones": list(setup.zones),
            "fvgTop": z.top if z else None,
            "fvgBottom": z.bottom if z else None,
            "fvgConfirmAt": z.ready_at if z else None,
            "fvgRetestAt": setup.touch_at,
            "bias": setup.bias,
            "confirmType": setup.choch_kind,
            "confirmAt": setup.choch_at,
            "session": "ny" if self._in_hours(self.ctx.bar if self.ctx else None) else "off",
        }

    def _first_m1_fvg(self, ctx: StrategyContext, direction: str, since: int,
                      until: int) -> Any | None:
        fvg1 = ctx.indicators.get("fvg1")
        if fvg1 is None:
            return None
        for z in reversed(getattr(fvg1, "zones", [])):
            ready = z.available_at + 60
            if ready < since:
                break
            if z.direction == direction and ready <= until:
                return z
        return None

    def _cancel_setup(self, ctx: StrategyContext, reason: str) -> None:
        if self.setup is not None:
            if self.setup.order_id is not None:
                ctx.engine.cancel_all()
                self.stats["cancelled"] += 1
            ctx.ignore(reason, fvg=(self.setup.zones or [None])[0])
        self.setup = None

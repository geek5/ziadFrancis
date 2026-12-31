"""Multi-timeframe FVG + CHoCH strategy (1m execution, 5m FVG, 15m bias).

Pipeline (all information is *closed* data, published at the close of the
candle that confirms it)::

    5m FVG published at the close of its 3rd candle  →  tracked here
    1m listener watches the 1m candles touching that zone
    each distinct touch opens a *pending setup* (touch → exit → new touch)
    a 1m CHoCH in the FVG direction confirms the setup
    entry at the open of the next 1m candle (market order)
    SL = latest confirmed swing beyond the structure, TP = RR × risk

Everything is configurable through ``PARAMS`` (see below) so the same class
runs every baseline and every filter combination of the study.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from ..core.types import Bar
from ..core.tz import NY, parse_hhmm
from ..core.visuals import rgba
from .base import BEAR, BULL, BaseStrategy, StrategyContext

BULL_COLOR = "#089981"
BEAR_COLOR = "#f23645"

#: default indicator set (the timeframes are overridden in ``__init__`` so the
#: three timeframe parameters really drive the run)
INDICATORS: dict[str, dict] = {
    "fvg": {"id": "fvg", "timeframe": "5m",
            "params": {"min_atr": 0.0, "mitigation": "wick", "inverse": False,
                       "max_zones": 40, "show_midline": False}},
    "fvg1": {"id": "fvg", "timeframe": "1m",
             "params": {"min_atr": 0.0, "mitigation": "wick", "inverse": False,
                        "max_zones": 8, "show_midline": False}},
    "structure": {"id": "market_structure", "timeframe": "1m",
                  "params": {"swing_length": 3}},
    "htf": {"id": "market_structure", "timeframe": "15m",
            "params": {"swing_length": 3}},
    "sweeps": {"id": "liquidity_sweeps", "timeframe": "1m",
               "params": {"swing_length": 5}},
    "sessions": {"id": "sessions"},
}

#: pristine copy: ``INDICATORS`` is patched per run by ``__init__``
_DEFAULT_INDICATORS = {k: dict(v) for k, v in INDICATORS.items()}


@dataclass
class Pool:
    """One 5-minute FVG followed by the 1-minute listener."""
    zid: str
    direction: str
    top: float
    bottom: float
    created_at: int
    available_at: int
    touches: int = 0
    first_touch_at: int | None = None
    last_touch_at: int | None = None
    inside: bool = False
    mitigation: float = 0.0
    invalidated: bool = False
    invalidated_at: int | None = None
    setups: int = 0
    trades: int = 0
    pending: dict | None = None
    zone: Any = None

    def alive(self, mode: str, max_trades: int) -> bool:
        """Still worth watching on the next 1m candle?"""
        if self.invalidated:
            return False
        if self.pending is not None:
            return True
        if self.setups >= max_trades:
            return False
        if mode == "fresh" and self.touches >= 1:
            return False
        return True


class FvgChochMtf(BaseStrategy):
    id = "fvg_choch_mtf"
    name = "FVG 5m + CHoCH 1m (multi-timeframe)"
    version = "1.0.0"
    description = ("5-minute Fair Value Gap touched by price, then a 1-minute "
                   "CHoCH confirms the entry. Configurable freshness, sweep, "
                   "displacement, waiting time, HTF bias and session filters.")
    INDICATORS = INDICATORS

    PARAMS = {
        "fvg_timeframe": {"default": "5m", "type": "select", "label": "FVG timeframe",
                          "options": [["5m", "5m"], ["15m", "15m"], ["1m", "1m"]]},
        "choch_timeframe": {"default": "1m", "type": "select", "label": "CHoCH timeframe",
                            "options": [["1m", "1m"], ["5m", "5m"]]},
        "htf_timeframe": {"default": "15m", "type": "select", "label": "Trend filter timeframe",
                          "options": [["15m", "15m"], ["5m", "5m"], ["1h", "1h"]]},
        "swing_length": {"default": 3, "type": "number", "label": "Swing length",
                         "min": 1, "max": 20, "step": 1},
        "freshness": {"default": "fresh", "type": "select", "label": "FVG freshness",
                      "options": [["fresh", "Fresh only"], ["touched", "Previously touched"],
                                  ["any", "Any touch"]]},
        "min_fvg_points": {"default": 0.0, "type": "number", "label": "Minimum FVG size (points)",
                           "min": 0, "max": 200, "step": 0.25},
        "min_fvg_atr": {"default": 0.0, "type": "number", "label": "Minimum FVG size (ATR 5m)",
                        "min": 0, "max": 3, "step": 0.1},
        "risk_reward": {"default": 1.0, "type": "number", "label": "Risk / Reward",
                        "min": 0.25, "max": 5.0, "step": 0.25},
        "sl_buffer_ticks": {"default": 0, "type": "number", "label": "Stop buffer (ticks)",
                            "min": 0, "max": 200, "step": 1},
        "require_sweep": {"default": False, "type": "bool",
                          "label": "Require a liquidity sweep before the CHoCH"},
        "displacement": {"default": "none", "type": "select", "label": "Displacement filter",
                         "options": [["none", "None"], ["body_atr", "Body ≥ ATR × mult"],
                                     ["new_fvg", "New 1m FVG in the same direction"]]},
        "displacement_atr": {"default": 1.0, "type": "number",
                             "label": "ATR multiplier for displacement",
                             "min": 0.5, "max": 5.0, "step": 0.1},
        "max_wait_minutes": {"default": 0, "type": "number",
                             "label": "Max wait touch → CHoCH (min, 0 = unlimited)",
                             "min": 0, "max": 240, "step": 1},
        "use_htf_bias": {"default": False, "type": "bool",
                         "label": "Align with the higher-timeframe structure"},
        "session": {"default": "all", "type": "select", "label": "Trading session",
                    "options": [["all", "All sessions"], ["asia", "Asia"],
                                ["london", "London"], ["ny_am", "New York AM"],
                                ["custom", "Custom window"]]},
        "session_start": {"default": "00:00", "type": "time", "label": "Custom start (NY)"},
        "session_end": {"default": "23:59", "type": "time", "label": "Custom end (NY)"},
        "risk_per_trade": {"default": 0.0, "type": "number",
                           "label": "Risk per trade (% equity, 0 = 1 contract)",
                           "min": 0, "max": 10, "step": 0.1},
        "max_trades_per_fvg": {"default": 1, "type": "number",
                               "label": "Max trades per FVG", "min": 1, "max": 10, "step": 1},
        "max_positions": {"default": 1, "type": "number",
                          "label": "Max simultaneous positions", "min": 1, "max": 5, "step": 1},
    }

    # ── lifecycle ────────────────────────────────────────────────────────
    def __init__(self, **params: Any):
        super().__init__(**params)
        # the engine reads ``strategy_cls.INDICATORS`` right after constructing
        # this instance: patching the class dict here is what makes the three
        # timeframe parameters actually drive the run.
        base = _DEFAULT_INDICATORS
        decl = {"fvg": {**base["fvg"], "timeframe": self.params["fvg_timeframe"]},
                "structure": {**base["structure"],
                              "timeframe": self.params["choch_timeframe"]}}
        # optional indicators: only declared (and therefore only computed) when
        # the matching filter is switched on
        if self.params["displacement"] == "new_fvg":
            decl["fvg1"] = {**base["fvg1"], "timeframe": self.params["choch_timeframe"]}
        if self.params["require_sweep"]:
            decl["sweeps"] = dict(base["sweeps"])
        if self.params["use_htf_bias"]:
            decl["htf"] = {**base["htf"], "timeframe": self.params["htf_timeframe"]}
        session = str(self.params["session"])
        if session not in ("all", "custom"):
            # the sessions indicator ships with asia/london disabled: switch on
            # the one the filter asks for, otherwise no bar would ever match
            decl["sessions"] = {**base["sessions"],
                                "params": {f"{session}_enabled": True}}
        type(self).INDICATORS = decl

    def initialize(self, context: StrategyContext) -> None:
        super().initialize(context)
        self.pools: dict[str, Pool] = {}
        self._active: list[Pool] = []
        self._tops = np.empty(0)
        self._bots = np.empty(0)
        self._dirty = True
        self._last_zid = 0
        self._sweeps: list[tuple[int, str]] = []
        self._seen_sweep_ids: set[int] = set()

    # ── main loop ────────────────────────────────────────────────────────
    def on_bar(self, bar: Bar, context: StrategyContext) -> None:
        ctx = context
        self._sync_zones(bar, ctx)
        if self._dirty:
            self._rebuild_active()
        self._update_pools(bar, ctx)
        self._clear_inside(bar)
        self._expire(bar, ctx)
        self._check_confirmations(bar, ctx)
        self._execute_pending(bar, ctx)

    # ── helpers ──────────────────────────────────────────────────────────
    def _bar_minutes(self, ctx: StrategyContext) -> int:
        local = ctx.now + NY.offset(ctx.now)
        return int((local % 86400) // 60)

    def _session_label(self, ctx: StrategyContext) -> str:
        """Session bucket of the current bar, for the by-session statistics."""
        m = self._bar_minutes(ctx)
        if m >= 20 * 60 or m < 2 * 60:
            return "asia"
        if 3 * 60 <= m < 8 * 60:
            return "london"
        if 8 * 60 <= m < 9 * 60 + 30:
            return "pre_market"
        if 9 * 60 + 30 <= m < 12 * 60:
            return "ny_am"
        return "other"

    def _session_ok(self, ctx: StrategyContext) -> bool:
        mode = str(self.params["session"])
        if mode == "all":
            return True
        if mode == "custom":
            m = self._bar_minutes(ctx)
            a = parse_hhmm(str(self.params["session_start"]))
            b = parse_hhmm(str(self.params["session_end"]))
            return a <= m < b if a < b else (m >= a or m < b)
        return bool(ctx.indicator("sessions").contains(ctx.now, mode))

    def _harvest_sweeps(self, ctx: StrategyContext) -> None:
        """Record the sweeps published by the liquidity indicator."""
        liq = ctx.indicators.get("sweeps")
        if liq is None:
            return
        for pool in getattr(liq, "levels", []):
            if pool.swept_at is None or id(pool) in self._seen_sweep_ids:
                continue
            self._seen_sweep_ids.add(id(pool))
            self._sweeps.append((pool.swept_at, pool.kind))
        if len(self._sweeps) > 4000:
            self._sweeps = self._sweeps[-2000:]

    def _sweep_since(self, since: int, until: int, side: str) -> bool:
        return any(kind == side and since <= t <= until for t, kind in self._sweeps)

    # ── 5m FVG tracking ──────────────────────────────────────────────────
    def _rebuild_active(self) -> None:
        mode = str(self.params["freshness"])
        cap = int(self.params["max_trades_per_fvg"])
        self._active = [p for p in self.pools.values() if p.alive(mode, cap)]
        self._tops = np.fromiter((p.top for p in self._active), float, len(self._active))
        self._bots = np.fromiter((p.bottom for p in self._active), float, len(self._active))
        self._dirty = False

    def _sync_zones(self, bar: Bar, ctx: StrategyContext) -> None:
        fvg = ctx.indicator("fvg")
        fvg_secs = {"5m": 300, "15m": 900, "1m": 60}.get(str(self.params["fvg_timeframe"]), 300)
        min_pts = float(self.params["min_fvg_points"])
        zones = getattr(fvg, "zones", [])
        # zones are appended in id order: only the tail can be new
        for z in reversed(zones):
            if z.zid <= self._last_zid:
                break
            ready = z.available_at + fvg_secs       # close of the formation candle
            if min_pts and (z.top - z.bottom) < min_pts:
                continue
            pool = Pool(zid=z.zid, direction=z.direction, top=z.top, bottom=z.bottom,
                        created_at=z.start_time, available_at=ready, zone=z)
            self.pools[z.zid] = pool
            self._draw_pool(pool)
            self._dirty = True
        if zones:
            self._last_zid = max(self._last_zid, max(z.zid for z in zones[-3:]))

        # invalidation: a *closed* 5m candle beyond the far side of the gap.
        # It is checked here on the 1m bar that closes the 5m bucket, so the
        # information is available at that exact moment (never earlier).
        if (bar.t + 60) % fvg_secs == 0 and self._active:
            for pool in list(self._active):
                if pool.invalidated:
                    continue
                if pool.direction == BULL and bar.c < pool.bottom:
                    pool.invalidated = True
                elif pool.direction == BEAR and bar.c > pool.top:
                    pool.invalidated = True
                else:
                    continue
                pool.invalidated_at = bar.t
                pool.pending = None
                self._draw_pool(pool)
                self._dirty = True

    def _update_pools(self, bar: Bar, ctx: StrategyContext) -> None:
        if not self._active:
            return
        hit = np.nonzero((bar.l <= self._tops) & (bar.h >= self._bots))[0]
        for k in hit:
            pool = self._active[int(k)]
            if bar.t < pool.available_at:
                continue
            bull = pool.direction == BULL
            depth = pool.top - pool.bottom
            if depth > 0:
                pen = ((pool.top - bar.l) if bull else (bar.h - pool.bottom)) / depth
                pool.mitigation = max(pool.mitigation, min(1.0, max(0.0, pen)))
            if pool.inside:
                continue
            # a brand new, distinct touch: the price had left the zone before
            pool.inside = True
            pool.touches += 1
            pool.last_touch_at = bar.t
            if pool.first_touch_at is None:
                pool.first_touch_at = bar.t
            self._maybe_arm(pool, bar, ctx)

    def _clear_inside(self, bar: Bar) -> None:
        """Leave the zones: a later return is a new, distinct touch."""
        if not self._active:
            return
        out = np.nonzero((bar.l > self._tops) | (bar.h < self._bots))[0]
        for k in out:
            self._active[int(k)].inside = False

    def _maybe_arm(self, pool: Pool, bar: Bar, ctx: StrategyContext) -> None:
        mode = str(self.params["freshness"])
        if mode == "fresh" and pool.touches != 1:
            return
        if mode == "touched" and pool.touches < 2:
            return
        if pool.setups >= int(self.params["max_trades_per_fvg"]):
            return
        pool.setups += 1
        wait = float(self.params["max_wait_minutes"] or 0)
        pool.pending = {"touch_time": bar.t,
                        "expires": bar.t + int(wait * 60) if wait else None,
                        "arm_bar": bar.t}
        ctx.set("armed", int(ctx.get("armed", 0)) + 1)

    def _expire(self, bar: Bar, ctx: StrategyContext) -> None:
        for pool in self._active:
            p = pool.pending
            if p and p.get("expires") and bar.t > p["expires"]:
                pool.pending = None
                self._dirty = True
                ctx.set("expired", int(ctx.get("expired", 0)) + 1)

    # ── signal confirmation ──────────────────────────────────────────────
    def _check_confirmations(self, bar: Bar, ctx: StrategyContext) -> None:
        rec = ctx.indicator("structure").last_choch
        if not rec or rec.get("time") != bar.t:
            return
        direction = BULL if rec["direction"] == BULL else BEAR
        for pool in self._active:
            p = pool.pending
            if p is None or p.get("direction") or pool.invalidated:
                continue
            if pool.direction != direction or p["touch_time"] >= bar.t:
                continue
            if not self._filters_ok(pool, bar, ctx, direction, p["touch_time"], bar.t):
                continue
            p["direction"] = direction
            p["choch_time"] = bar.t
            p["choch_level"] = rec.get("level")

    def on_indicator_event(self, event: Any, context: StrategyContext) -> None:
        if event.type in ("sweep_low", "sweep_high"):
            self._sweeps.append((event.time, "low" if event.type == "sweep_low" else "high"))

    def _filters_ok(self, pool: Pool, bar: Bar, ctx: StrategyContext, direction: str,
                    touch_time: int, choch_time: int) -> bool:
        if not self._session_ok(ctx):
            ctx.ignore("outside the trading session")
            return False
        if self.params["use_htf_bias"]:
            trend = int(getattr(ctx.indicator("htf"), "trend", 0) or 0)
            want = 1 if direction == BULL else -1
            if trend != want:
                ctx.ignore("HTF bias not aligned", trend=trend)
                return False
        if self.params["require_sweep"]:
            self._harvest_sweeps(ctx)          # catches a sweep printed on this very bar
            side = "low" if direction == BULL else "high"
            if not self._sweep_since(touch_time, choch_time, side):
                ctx.ignore("no liquidity sweep between the touch and the CHoCH")
                return False
        disp = str(self.params["displacement"])
        if disp == "body_atr":
            atr = getattr(ctx.indicator("structure"), "atr", None) or 0.0
            body = abs(bar.c - bar.o)
            if atr <= 0 or body < float(self.params["displacement_atr"]) * atr:
                ctx.ignore("displacement body below ATR threshold")
                return False
        return True

    def _execute_pending(self, bar: Bar, ctx: StrategyContext) -> None:
        """Enter on the bar that confirms the signal (fill = next bar open)."""
        disp = str(self.params["displacement"])
        for pool in list(self._active):
            p = pool.pending
            if p is None or not p.get("direction") or p.get("done"):
                continue
            direction = p["direction"]
            if disp == "new_fvg" and p["choch_time"] != bar.t:
                # wait for a 1m FVG in the same direction, published after the CHoCH
                if not self._fresh_1m_fvg(bar, ctx, direction, p["choch_time"]):
                    continue
            elif disp == "new_fvg":
                if not self._fresh_1m_fvg(bar, ctx, direction, p["choch_time"]):
                    continue
            if not self._can_open(ctx):
                continue
            p["done"] = True
            self._dirty = True
            self._enter(pool, bar, ctx, direction, p)
            pool.pending = None

    def _fresh_1m_fvg(self, bar: Bar, ctx: StrategyContext, direction: str,
                      since: int) -> bool:
        fvg1 = ctx.indicators.get("fvg1")
        if fvg1 is None:
            return False
        zones = getattr(fvg1, "zones", [])
        for z in reversed(zones):
            ready = z.available_at + 60
            if ready <= since:
                break
            if z.direction == direction and ready <= bar.t:
                return True
        return False

    def _can_open(self, ctx: StrategyContext) -> bool:
        slots = int(self.params["max_positions"])
        open_now = len(getattr(ctx.engine, "positions", []) or [])
        return open_now < slots

    def _qty(self, ctx: StrategyContext, risk_points: float) -> float:
        pct = float(self.params["risk_per_trade"] or 0.0)
        if pct <= 0 or risk_points <= 0:
            return 1.0
        spec = ctx.engine.spec
        equity = float(getattr(ctx.engine, "balance", 0.0) or 0.0)
        risk_cash = equity * pct / 100.0
        qty = risk_cash / (risk_points * spec.point_value)
        return max(1.0, float(int(qty)))

    # ── orders + drawing ─────────────────────────────────────────────────
    def _enter(self, pool: Pool, bar: Bar, ctx: StrategyContext, direction: str,
               pend: dict) -> None:
        st = ctx.indicator("structure")
        spec = ctx.engine.spec
        buffer = float(self.params["sl_buffer_ticks"]) * spec.tick_size
        if direction == BULL:
            sw = getattr(st, "last_swing_low", None)
            ref = sw.price if sw is not None and sw.confirmed_at <= bar.t else None
            if ref is None:
                pool.pending = None
                return
            stop = float(ref) - buffer
            entry = bar.c
            risk = entry - stop
            if risk <= 0:
                pool.pending = None
                return
            tp = entry + float(self.params["risk_reward"]) * risk
        else:
            sw = getattr(st, "last_swing_high", None)
            ref = sw.price if sw is not None and sw.confirmed_at <= bar.t else None
            if ref is None:
                pool.pending = None
                return
            stop = float(ref) + buffer
            entry = bar.c
            risk = stop - entry
            if risk <= 0:
                pool.pending = None
                return
            tp = entry - float(self.params["risk_reward"]) * risk
        qty = self._qty(ctx, risk)
        meta = {"fvgId": pool.zid, "fvgTouches": pool.touches, "session": self._session_label(ctx),
                "touchTime": pend["touch_time"],
                "chochTime": pend["choch_time"],
                "entryReason": (f"FVG {pool.direction} @ [{pool.bottom:.2f}, {pool.top:.2f}] "
                                f"touch #{pool.touches} → CHoCH {direction} @ {bar.c:.2f}")}
        if direction == BULL:
            ctx.buy(qty, stop_loss=stop, take_profit=tp, reason="fvg_choch_mtf",
                    tag=pool.zid, meta=meta)
        else:
            ctx.sell(qty, stop_loss=stop, take_profit=tp, reason="fvg_choch_mtf",
                     tag=pool.zid, meta=meta)
        pool.trades += 1
        ctx.note("entry", direction=direction, price=entry, stop=stop, tp=tp,
                 fvgId=pool.zid, touches=pool.touches)
        colour = BULL_COLOR if direction == BULL else BEAR_COLOR
        for wid, price, text, style in (
            ("entry", entry, "Entry", {"color": colour, "lineWidth": 2, "lineStyle": 0}),
            ("sl", stop, "SL", {"color": BEAR_COLOR if direction == BULL else BULL_COLOR,
                                "lineWidth": 1, "lineStyle": 2}),
            ("tp", tp, "TP", {"color": "#64748b", "lineWidth": 1, "lineStyle": 2}),
        ):
            ctx.annotate("horizontalLine", f"fvgmtf:{wid}:{bar.t}", startTime=bar.t,
                         endTime=None, availableAt=bar.t, price=float(price),
                         extendRight=True, status="active", label=text, style=style)

    def _draw_pool(self, pool: Pool) -> None:
        """Compact 3-candle box for the 5m FVG (same look as the FVG indicator)."""
        ctx = self.ctx
        if ctx is None:
            return
        bull = pool.direction == BULL
        col = BULL_COLOR if bull else BEAR_COLOR
        ctx.annotate("rectangle", f"fvgmtf:{pool.zid}",
                     startTime=pool.created_at,
                     endTime=pool.invalidated_at or (pool.available_at),
                     availableAt=pool.available_at, status="invalidated" if pool.invalidated else "active",
                     top=pool.top, bottom=pool.bottom, direction=pool.direction,
                     extendRight=False, label="FVG 5m",
                     style={"fillColor": rgba(col, 0.12), "borderColor": rgba(col, 0.5),
                            "borderWidth": 1, "borderSides": "tb"},
                     touches=pool.touches)

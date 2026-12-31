"""Trading Sessions indicator.

Every session is expressed in **New York** time (see the table in the
specification).  For each session instance we compute Open / High / Low /
Close / Midpoint / Range / Volume, the timestamp of the extremes, the state of
the upper and lower liquidity and the timestamp of the first sweep of each
level.

Look-ahead guard
----------------
``instance.high``/``instance.low`` are *provisional* while the session is
running.  A strategy may only read the **final** values through
:meth:`TradingSessions.final_high` / :meth:`final_low` (or the
``*_final`` fields of :meth:`get_state`), which are published only once the
session has closed — i.e. on the first bar after the session window.

Sweep definition (also used by the strategies)
----------------------------------------------
A session level is *swept* when, **after** the session has closed, a later
bar trades strictly beyond it (``high > session high`` for the upper level,
``low < session low`` for the lower level).  A bar that merely trades *at*
the level is a *touch*, not a sweep.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..core.tz import NY, parse_hhmm
from ..core.types import Bar
from ..core.visuals import rgba
from .base import BaseIndicator, IndicatorContext

# name -> (start, end) in New York time, plus drawing defaults
SESSION_DEFAULTS: dict[str, dict[str, Any]] = {
    "asia":      {"start": "20:00", "end": "02:00", "color": "#6c8ebf", "label": "Asia"},
    "london":    {"start": "03:00", "end": "08:00", "color": "#b85450", "label": "London"},
    "pre_market": {"start": "08:00", "end": "09:30", "color": "#d6b656", "label": "Pre-market"},
    "ny_am":     {"start": "09:30", "end": "12:00", "color": "#82b366", "label": "NY AM"},
    "or_15":     {"start": "09:30", "end": "09:45", "color": "#9673a6", "label": "OR 15m"},
    "or_30":     {"start": "09:30", "end": "10:00", "color": "#a680b8", "label": "OR 30m"},
}

SESSION_ORDER = ["asia", "london", "pre_market", "ny_am", "or_15", "or_30"]

#: sessions whose liquidity the strategy engine watches by default
LIQUIDITY_SESSIONS = ["pre_market", "or_15", "or_30", "asia", "london"]


@dataclass
class SessionInstance:
    name: str
    start_ts: int
    end_ts: int
    open: float = 0.0
    high: float = 0.0
    low: float = 0.0
    close: float = 0.0
    volume: float = 0.0
    high_time: int = 0
    low_time: int = 0
    bars: int = 0
    complete: bool = False
    high_touched_at: int | None = None
    low_touched_at: int | None = None
    high_swept_at: int | None = None
    low_swept_at: int | None = None

    @property
    def mid(self) -> float:
        return (self.high + self.low) / 2

    @property
    def range_points(self) -> float:
        return self.high - self.low

    @property
    def high_state(self) -> str:
        return "swept" if self.high_swept_at else ("touched" if self.high_touched_at else "intact")

    @property
    def low_state(self) -> str:
        return "swept" if self.low_swept_at else ("touched" if self.low_touched_at else "intact")

    def to_dict(self) -> dict:
        return {
            "name": self.name, "startTs": self.start_ts, "endTs": self.end_ts,
            "open": self.open, "high": self.high, "low": self.low, "close": self.close,
            "mid": self.mid, "range": self.range_points, "volume": self.volume,
            "highTime": self.high_time, "lowTime": self.low_time, "bars": self.bars,
            "complete": self.complete,
            "upperState": self.high_state, "lowerState": self.low_state,
            "upperSweptAt": self.high_swept_at, "lowerSweptAt": self.low_swept_at,
            "upperTouchedAt": self.high_touched_at, "lowerTouchedAt": self.low_touched_at,
        }


def _build_params() -> dict[str, dict]:
    p: dict[str, dict] = {
        "definitions": {
            "default": {}, "type": "json", "label": "Session definitions override",
            "help": "{'name': {'start':'HH:MM','end':'HH:MM','color':'#rrggbb'}}",
        },
        "max_instances": {"default": 12, "type": "number", "label": "Max drawn sessions", "min": 1, "max": 200, "step": 1},
        "extend_mode": {
            "default": "sweep", "type": "select", "label": "Line extension",
            "options": [["none", "None"], ["contact", "First contact"], ["sweep", "First sweep"], ["hours", "Fixed hours"]],
        },
        "extend_hours": {"default": 2.0, "type": "number", "label": "Extension (hours)", "min": 0.1, "max": 24, "step": 0.5},
        "show_mid": {"default": True, "type": "bool", "label": "Show midpoint"},
        "show_labels": {"default": True, "type": "bool", "label": "Show labels"},
    }
    for name in SESSION_ORDER:
        p[f"{name}_enabled"] = {"default": name in ("pre_market", "or_15", "or_30", "ny_am"), "type": "bool", "label": f"{name} enabled"}
        p[f"{name}_color"] = {"default": SESSION_DEFAULTS[name]["color"], "type": "color", "label": f"{name} colour"}
        p[f"{name}_opacity"] = {"default": 0.12, "type": "number", "label": f"{name} opacity", "min": 0, "max": 0.8, "step": 0.02}
        p[f"{name}_show_levels"] = {"default": True, "type": "bool", "label": f"{name} levels"}
        p[f"{name}_extend"] = {"default": "inherit", "type": "select", "label": f"{name} extension",
                               "options": [["inherit", "Inherit"], ["none", "None"], ["contact", "Contact"], ["sweep", "Sweep"], ["hours", "Hours"]]}
    return p


class TradingSessions(BaseIndicator):
    id = "sessions"
    name = "Trading Sessions"
    version = "1.0.0"
    description = "Asia / London / Pre-market / NY AM / Opening Ranges with liquidity tracking (New York time)."
    category = "session"
    candle_priority = 10
    PARAMS = _build_params()

    # ── setup ────────────────────────────────────────────────────────────
    def _reset(self) -> None:
        self.defs = self._resolve_definitions()
        self.instances: dict[str, SessionInstance] = {}      # key -> instance
        self.by_name: dict[str, list[SessionInstance]] = {n: [] for n in self.defs}
        self.open_instances: dict[str, SessionInstance] = {}
        self._containing = self._build_minute_table()
        self._max = int(self.params["max_instances"])
        self.latest_complete: dict[str, SessionInstance] = {}

    def _resolve_definitions(self) -> dict[str, dict]:
        defs: dict[str, dict] = {}
        for name in SESSION_ORDER:
            if not self.params.get(f"{name}_enabled", False):
                continue
            base = dict(SESSION_DEFAULTS[name])
            base["color"] = self.params.get(f"{name}_color", base["color"])
            base["opacity"] = self.params.get(f"{name}_opacity", 0.12)
            base["showLevels"] = self.params.get(f"{name}_show_levels", True)
            ext = self.params.get(f"{name}_extend", "inherit")
            base["extend"] = self.params["extend_mode"] if ext == "inherit" else ext
            defs[name] = base
        override = self.params.get("definitions") or {}
        for name, spec in override.items():
            if name in defs:
                defs[name].update(spec)
            else:
                defs[name] = {**{"color": "#888888", "opacity": 0.1, "showLevels": True,
                                  "extend": self.params["extend_mode"], "label": name}, **spec}
        for d in defs.values():
            d["start_min"] = parse_hhmm(d["start"])
            d["end_min"] = parse_hhmm(d["end"])
        return defs

    def _build_minute_table(self) -> list[tuple[str, ...]]:
        table: list[tuple[str, ...]] = []
        for m in range(1440):
            names = []
            for name, d in self.defs.items():
                s, e = d["start_min"], d["end_min"]
                inside = (s <= m < e) if s < e else (m >= s or m < e)
                if inside:
                    names.append(name)
            table.append(tuple(names))
        return table

    def _start_ts_for(self, name: str, bar: Bar, day_start: int, m: int) -> int:
        d = self.defs[name]
        s = d["start_min"] * 60
        return day_start + (s if m * 60 >= s else s - 86400)

    # ── per bar ──────────────────────────────────────────────────────────
    def on_bar(self, bar: Bar, context: IndicatorContext | None = None) -> None:
        ts = bar.t
        off = NY.offset(ts)
        local = ts + off
        m = (local % 86400) // 60
        day_start = local - (local % 86400) - off

        # 1. close sessions whose window ended
        for name in list(self.open_instances):
            inst = self.open_instances[name]
            if ts >= inst.end_ts:
                self._close(inst)

        # 2. update the session(s) containing this bar
        for name in self._containing[m]:
            d = self.defs[name]
            st = self._start_ts_for(name, bar, day_start, m)
            key = f"{name}:{st}"
            inst = self.instances.get(key)
            if inst is None:
                # the opening bar seeds the OHLCV of the instance
                inst = self._open(name, st, st + (d["end_min"] - d["start_min"]) % 1440 * 60 or 86400, bar)
                self.instances[key] = inst
            else:
                self._update(inst, bar)

        # 3. liquidity sweep checks against all completed sessions
        self._check_sweeps(bar)

        self.bars_seen += 1

    def _open(self, name: str, start_ts: int, end_ts: int, bar: Bar) -> SessionInstance:
        if end_ts <= start_ts:
            end_ts = start_ts + 86400
        inst = SessionInstance(name=name, start_ts=start_ts, end_ts=end_ts,
                               open=bar.o, high=bar.h, low=bar.l, close=bar.c,
                               volume=bar.v, high_time=bar.t, low_time=bar.t, bars=1)
        self.by_name.setdefault(name, []).append(inst)
        self.open_instances[name] = inst
        self.emit("session_start", bar, session=name, startTs=start_ts, endTs=end_ts)
        self._draw(inst)
        self._prune()
        return inst

    def _update(self, inst: SessionInstance, bar: Bar) -> None:
        inst.bars += 1
        inst.close = bar.c
        inst.volume += bar.v
        if bar.h > inst.high:
            inst.high, inst.high_time = bar.h, bar.t
        if bar.l < inst.low:
            inst.low, inst.low_time = bar.l, bar.t
        self._draw(inst, update_only=True)

    def _close(self, inst: SessionInstance) -> None:
        inst.complete = True
        self.open_instances.pop(inst.name, None)
        self.latest_complete[inst.name] = inst
        self.emit("session_end", Bar(inst.end_ts, inst.close, inst.close, inst.close, inst.close, 0),
                  session=inst.name, high=inst.high, low=inst.low, open=inst.open,
                  close=inst.close, mid=inst.mid, range=inst.range_points, startTs=inst.start_ts)
        self._draw(inst, final=True)

    def _check_sweeps(self, bar: Bar) -> None:
        for name, insts in self.by_name.items():
            if not insts:
                continue
            inst = insts[-1]
            if not inst.complete:
                continue
            changed = False
            if inst.high_swept_at is None:
                if bar.h > inst.high:
                    inst.high_swept_at = bar.t
                    changed = True
                    self.emit("sweep", bar, direction="bullish", level=inst.high, session=name,
                              side="high", sessionStart=inst.start_ts)
                elif bar.h >= inst.high and inst.high_touched_at is None:
                    inst.high_touched_at = bar.t
                    changed = True
                    self.emit("touch", bar, direction="bullish", level=inst.high, session=name, side="high")
            if inst.low_swept_at is None:
                if bar.l < inst.low:
                    inst.low_swept_at = bar.t
                    changed = True
                    self.emit("sweep", bar, direction="bearish", level=inst.low, session=name,
                              side="low", sessionStart=inst.start_ts)
                elif bar.l <= inst.low and inst.low_touched_at is None:
                    inst.low_touched_at = bar.t
                    changed = True
                    self.emit("touch", bar, direction="bearish", level=inst.low, session=name, side="low")
            if changed:
                self._draw(inst, final=inst.complete)

    # ── drawing ──────────────────────────────────────────────────────────
    def _extend_to(self, inst: SessionInstance, side: str, level: float) -> int | None:
        """Timestamp where the level line must stop.

        A session level is only *live* while price has not reached it: the line
        is drawn from the session end up to the **first contact** (a touch or a
        sweep, whichever comes first) and then stops there.  A level that price
        never reached keeps extending to the right (``None`` -> ``extendRight``).
        """
        mode = self.defs[inst.name]["extend"]
        if mode == "none":
            return None
        hit = inst.high_swept_at if side == "high" else inst.low_swept_at
        touch = inst.high_touched_at if side == "high" else inst.low_touched_at
        contacts = [t for t in (touch, hit) if t]
        first_contact = min(contacts) if contacts else None
        if mode == "hours":
            limit = inst.end_ts + int(float(self.params["extend_hours"]) * 3600)
            return min(limit, first_contact) if first_contact else limit
        # "contact" and "sweep" both stop on first contact: once price trades at
        # the level the liquidity is gone, whatever the mode says.
        return first_contact

    def _draw(self, inst: SessionInstance, update_only: bool = False, final: bool = False) -> None:
        d = self.defs[inst.name]
        color = d["color"]
        base = f"session:{inst.name}:{inst.start_ts}"
        end_time = inst.end_ts if inst.complete else None
        self.put_visual(self.make_visual(
            "sessionBox", base, start=inst.start_ts, end=end_time,
            available_at=inst.start_ts,
            status="complete" if inst.complete else "provisional",
            top=inst.high, bottom=inst.low,
            style={"fillColor": rgba(color, d["opacity"]), "borderColor": rgba(color, 0.55),
                   "borderWidth": 1},
            session=inst.name, extendRight=False, label=d.get("label", inst.name),
            provisional=not inst.complete,
        ))
        if not d["showLevels"]:
            return
        for side, level, lt in (("high", inst.high, inst.high_time),
                                ("low", inst.low, inst.low_time)):
            sid = f"{base}:{side}"
            ext = self._extend_to(inst, side, level)
            self.put_visual(self.make_visual(
                "horizontalLine", sid, start=inst.start_ts, end=ext,
                available_at=inst.start_ts,
                status=("complete" if inst.complete else "provisional"),
                price=level,
                style={"color": color, "lineWidth": 1, "lineStyle": 0 if side == "high" else 0,
                       "opacity": 0.85},
                extendRight=ext is None,
                session=inst.name, side=side, extremeTime=lt,
                sweptAt=inst.high_swept_at if side == "high" else inst.low_swept_at,
                provisional=not inst.complete,
            ))
        if self.params.get("show_mid"):
            self.put_visual(self.make_visual(
                "horizontalLine", f"{base}:mid", start=inst.start_ts, end=inst.end_ts if inst.complete else None,
                available_at=inst.start_ts,
                status=("complete" if inst.complete else "provisional"),
                price=inst.mid,
                style={"color": color, "lineWidth": 1, "lineStyle": 2, "opacity": 0.5},
                extendRight=False, session=inst.name, side="mid",
            ))
        if self.params.get("show_labels") and final:
            self.put_visual(self.make_visual(
                "label", f"{base}:label", start=inst.start_ts, end=inst.start_ts,
                available_at=inst.end_ts, status="complete",
                price=inst.high, text=f"{d.get('label', inst.name)}  H {inst.high:.2f}  L {inst.low:.2f}",
                style={"color": color, "backgroundColor": rgba(color, 0.18), "fontSize": 10},
                position="top", session=inst.name,
            ))

    def _prune(self) -> None:
        if self._max <= 0:
            return
        keep: list[SessionInstance] = []
        for insts in self.by_name.values():
            keep.extend(insts[-self._max:])
        keys = {f"session:{i.name}:{i.start_ts}" for i in keep}
        for vid in list(self.visuals):
            if vid.startswith("session:") and not any(vid.startswith(k) for k in keys):
                del self.visuals[vid]

    # ── strategy facing API ──────────────────────────────────────────────
    def contains(self, ts: int, name: str) -> bool:
        """True when the epoch timestamp ``ts`` falls inside session ``name``.

        The minute table is built in New York time, so daylight saving is
        handled exactly like the drawn session boxes.
        """
        if name not in self.defs:
            return False
        m = int(((ts + NY.offset(ts)) % 86400) // 60)
        return name in self._containing[m]

    def instance(self, name: str) -> SessionInstance | None:
        """Latest instance of a session (may still be running)."""
        insts = self.by_name.get(name)
        return insts[-1] if insts else None

    def last_complete(self, name: str) -> SessionInstance | None:
        for inst in reversed(self.by_name.get(name, [])):
            if inst.complete:
                return inst
        return None

    def final_high(self, name: str) -> float | None:
        inst = self.last_complete(name)
        return inst.high if inst else None

    def final_low(self, name: str) -> float | None:
        inst = self.last_complete(name)
        return inst.low if inst else None

    def was_swept(self, name: str, side: str = "low") -> bool:
        inst = self.last_complete(name)
        if inst is None:
            return False
        return bool(inst.low_swept_at) if side == "low" else bool(inst.high_swept_at)

    def swept_at(self, name: str, side: str = "low") -> int | None:
        inst = self.last_complete(name)
        if inst is None:
            return None
        return inst.low_swept_at if side == "low" else inst.high_swept_at

    def get_state(self) -> dict:
        return {
            "sessions": {
                name: (self.by_name[name][-1].to_dict() if self.by_name.get(name) else None)
                for name in self.defs
            },
            "open": list(self.open_instances),
        }

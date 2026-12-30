"""Indicator execution service shared by the API, the backtester and the replay.

This is the single code path that turns a candle series into indicator state,
events and visual elements.  Caching is keyed by (instrument, timeframe,
indicator, version, parameters, period) so the Viewer never recomputes what the
backtester already computed.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any, Iterable

from ..core.types import BarSeries
from .base import BaseIndicator, IndicatorContext, IndicatorEvent
from . import registry

_CACHE: dict[str, dict] = {}
_CACHE_ORDER: list[str] = []
_MAX_CACHE = 64


def cache_key(instrument: str, timeframe: str, indicator_id: str, version: str,
              params: dict, start: int | None, end: int | None) -> str:
    blob = json.dumps([instrument, timeframe, indicator_id, version, params, start, end],
                      sort_keys=True, default=str)
    return hashlib.sha1(blob.encode()).hexdigest()


def prune_visuals(visuals: Iterable[dict], start: int | None, end: int | None) -> list[dict]:
    """Keep only the elements that intersect the requested time window."""
    out = []
    for v in visuals:
        t0 = v.get("startTime") or v.get("time") or 0
        t1 = v.get("endTime") or v.get("time") or t0
        if end is not None and t0 > end:
            continue
        if start is not None:
            extends = bool(v.get("extendRight")) or v.get("visibleTo") is None and t1 is None
            if t1 is None or t1 > end if end is not None else False:
                extends = True
            if t1 < start and not extends:
                continue
        out.append(v)
    return out


@dataclass
class IndicatorRun:
    indicator: BaseIndicator
    visuals: list[dict]
    events: list[IndicatorEvent]
    candle_colors: dict[int, dict]
    state: dict


def run_indicator(indicator_id: str, params: dict | None = None,
                  series: BarSeries | None = None, *,
                  instrument: str = "", timeframe: str = "",
                  start: int | None = None, end: int | None = None,
                  use_cache: bool = True) -> IndicatorRun:
    """Compute one indicator over a series (cached)."""
    cls = registry.get(indicator_id)
    params = dict(params or {})
    if series is None:
        from ..data.loaders.loader import load_series
        series = load_series(instrument, timeframe, start, end)
    key = cache_key(series.instrument or instrument, series.timeframe or timeframe,
                    indicator_id, cls.version, params, start, end)
    if use_cache and key in _CACHE:
        cached = _CACHE[key]
        return IndicatorRun(cached["ind"], cached["visuals"], cached["events"],
                            cached["colors"], cached["state"])

    ind = cls(**params)
    ctx = IndicatorContext(series.instrument or instrument,
                           series.timeframe or timeframe)
    ind.run(series, ctx)
    run = IndicatorRun(
        indicator=ind,
        visuals=ind.get_visuals(),
        events=list(ind.get_events()),
        candle_colors=ind.get_candle_colors(),
        state=ind.get_state(),
    )
    if use_cache:
        _CACHE[key] = {"ind": ind, "visuals": run.visuals, "events": run.events,
                       "colors": run.candle_colors, "state": run.state}
        _CACHE_ORDER.append(key)
        if len(_CACHE_ORDER) > _MAX_CACHE:
            _CACHE.pop(_CACHE_ORDER.pop(0), None)
    return run


def merge_candle_colors(color_maps: list[tuple[int, dict[int, dict]]]) -> dict[int, dict]:
    """Resolve conflicts when several indicators colour the same candle.

    Higher ``priority`` wins; ties are broken by declaration order.
    """
    out: dict[int, dict] = {}
    for priority, cmap in color_maps:
        for t, rec in cmap.items():
            cur = out.get(t)
            if cur is None or priority >= cur.get("priority", 0):
                out[t] = {**rec, "priority": priority}
    return out


def compute_many(definitions: list[dict], instrument: str, timeframe: str,
                 start: int | None = None, end: int | None = None,
                 visual_start: int | None = None, visual_end: int | None = None,
                 max_visuals: int = 20000) -> dict:
    """Run several indicators and return the merged render payload."""
    from ..data.loaders.loader import load_series

    series = load_series(instrument, timeframe, start, end)
    visuals: list[dict] = []
    events: list[dict] = []
    states: dict[str, dict] = {}
    color_maps: list[tuple[int, dict[int, dict]]] = []
    errors: list[dict] = []

    for definition in definitions:
        iid = definition.get("id") or definition.get("indicatorId")
        params = definition.get("params") or {}
        try:
            run = run_indicator(iid, params, series=series, use_cache=False)
        except Exception as exc:  # noqa: BLE001 - surfaced to the API consumer
            errors.append({"indicatorId": iid, "error": str(exc)})
            continue
        visuals.extend(prune_visuals(run.visuals, visual_start, visual_end))
        events.extend([e.to_dict() for e in run.events
                       if (visual_start is None or e.time >= visual_start)
                       and (visual_end is None or e.time <= visual_end)])
        states[iid] = _jsonable(run.state)
        color_maps.append((run.indicator.candle_priority, run.candle_colors))

    colors = merge_candle_colors(color_maps)
    if len(visuals) > max_visuals:
        visuals = _cap_visuals(visuals, max_visuals)

    return {
        "instrument": instrument, "timeframe": timeframe,
        "candles": len(series),
        "visuals": visuals,
        "candleColors": list(colors.values()),
        "events": events,
        "states": states,
        "errors": errors,
    }


def _cap_visuals(visuals: list[dict], limit: int) -> list[dict]:
    """Keep the most recent elements when the payload gets too large."""
    def key(v: dict) -> int:
        return v.get("availableAt") or v.get("startTime") or 0
    visuals = sorted(visuals, key=key)
    return visuals[-limit:]


def _jsonable(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)

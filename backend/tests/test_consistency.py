"""The same indicator must give the same answer everywhere.

* full-series calculation == incremental (replay) calculation at every point
* Indicator Engine == Chart Viewer service == Replay Engine
"""
from __future__ import annotations

import json

import pytest

from backend.indicators import registry, service
from backend.indicators.base import IndicatorContext
from backend.replay.engine import ReplayManager

from .conftest import make_walk

INDICATOR_IDS = sorted(registry.all_indicators())


def _events_sig(ind):
    return [
        (e.type, e.time, e.direction, round(e.level, 6) if e.level is not None else None)
        for e in ind.get_events()
    ]


def _visual_ids(ind):
    return sorted(v["id"] for v in ind.get_visuals())


@pytest.mark.parametrize("indicator_id", INDICATOR_IDS)
def test_full_series_matches_incremental_prefix(indicator_id):
    """Events produced on a prefix must be exactly the events of the full run
    up to that point: this is the no-look-ahead guarantee for indicators."""
    series = make_walk(900, seed=17)
    full = registry.create(indicator_id)
    full.run(series)

    cut = 600
    prefix_series = series.slice(0, cut)
    prefix = registry.create(indicator_id)
    prefix.run(prefix_series)
    limit_ts = int(prefix_series.ts[-1])

    full_events = _events_sig(full)
    prefix_events = _events_sig(prefix)
    trimmed = [e for e in full_events if e[1] <= limit_ts]
    assert prefix_events == trimmed


@pytest.mark.parametrize("indicator_id", INDICATOR_IDS)
def test_visual_state_at_the_cut_is_identical(indicator_id):
    """Snapshotting the full run at the cut must equal the prefix run."""
    series = make_walk(900, seed=17)
    cut = 600
    full = registry.create(indicator_id)
    ctx = IndicatorContext("MNQ", "15s")
    full.initialize(ctx)
    snapshot = None
    for i in range(len(series)):
        full.on_bar(series.bar(i), ctx)
        if i == cut - 1:
            snapshot = json.loads(json.dumps(full.get_visuals(), default=str))
            break
    prefix = registry.create(indicator_id)
    prefix.run(series.slice(0, cut))
    prefix_visuals = json.loads(json.dumps(prefix.get_visuals(), default=str))
    assert len(snapshot) == len(prefix_visuals)
    for a, b in zip(snapshot, prefix_visuals):
        assert a["id"] == b["id"]
        # everything except the volatile fields must match exactly
        for key in ("type", "startTime", "availableAt", "status", "top", "bottom", "price"):
            if key in a and key in b:
                assert a[key] == b[key], f"{a['id']} differs on {key}"


@pytest.mark.parametrize("indicator_id", INDICATOR_IDS)
def test_indicator_is_reproducible(indicator_id):
    series = make_walk(400, seed=5)
    a = registry.create(indicator_id)
    a.run(series)
    b = registry.create(indicator_id)
    b.run(series)
    assert _events_sig(a) == _events_sig(b)
    assert _visual_ids(a) == _visual_ids(b)
    assert a.get_state() == b.get_state()


def test_viewer_service_returns_the_same_as_a_direct_run(monkeypatch):
    series = make_walk(500, seed=8)
    monkeypatch.setattr("backend.data.loaders.loader.load_series",
                        lambda *a, **k: series)
    payload = service.compute_many(
        [{"id": "market_structure", "params": {"swing_length": 4}}],
        "MNQ", "15s",
    )
    direct = registry.create("market_structure", swing_length=4)
    direct.run(series)
    assert {v["id"] for v in payload["visuals"]} == {v["id"] for v in direct.get_visuals()}
    assert len(payload["events"]) == len(direct.get_events())


def test_replay_engine_state_matches_the_batch_engine(monkeypatch):
    series = make_walk(400, seed=13)
    monkeypatch.setattr("backend.replay.engine.load_series", lambda *a, **k: series)

    manager = ReplayManager()
    session = manager.create(instrument="MNQ", timeframe="15s",
                             indicators=[{"id": "market_structure",
                                          "params": {"swing_length": 4}},
                                         {"id": "sessions", "params": {}}],
                             warmup_bars=0)
    steps = 250
    session.step(steps)

    reference_events: dict[str, list] = {}
    for name, ind in session.indicators.items():
        reference = registry.create(ind.id, **ind.params)
        reference.run(series.slice(0, steps))
        assert ind.get_state() == reference.get_state(), name
        reference_events[name] = [e.to_dict() for e in reference.get_events()]
    replayed = [e for e in session.event_log if e["time"] <= int(series.ts[steps - 1])]
    assert len(replayed) == sum(len(v) for v in reference_events.values())


def test_replay_never_returns_future_visuals(monkeypatch):
    series = make_walk(400, seed=4)
    monkeypatch.setattr("backend.replay.engine.load_series", lambda *a, **k: series)
    session = ReplayManager().create(instrument="MNQ", timeframe="15s",
                                     indicators=[{"id": "market_structure", "params": {}},
                                                 {"id": "fvg", "params": {}}])
    state = session.step(120)
    now = state["now"]
    for v in state["visuals"]:
        assert (v.get("availableAt") or v.get("startTime") or 0) <= now


def test_cache_key_changes_with_parameters_and_version():
    base = service.cache_key("MNQ", "15s", "fvg", "1.0.0", {"min_atr": 0.5}, None, None)
    other_params = service.cache_key("MNQ", "15s", "fvg", "1.0.0", {"min_atr": 1.0}, None, None)
    other_version = service.cache_key("MNQ", "15s", "fvg", "1.1.0", {"min_atr": 0.5}, None, None)
    assert base != other_params != other_version != base


def test_indicator_events_are_json_serialisable():
    series = make_walk(300, seed=3)
    for iid in INDICATOR_IDS:
        ind = registry.create(iid)
        ind.run(series)
        json.dumps([e.to_dict() for e in ind.get_events()])
        json.dumps(ind.get_visuals())

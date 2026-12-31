"""Trading Sessions: New York windows, midnight crossing and DST."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from backend.core.tz import NY, parse_hhmm
from backend.indicators.sessions import SESSION_DEFAULTS, TradingSessions
from backend.core.types import BarSeries

from .conftest import make_flat


def _local(ts: int):
    return datetime.fromtimestamp(ts, tz=NY.tz)


def run_sessions(series: BarSeries, **params) -> TradingSessions:
    ind = TradingSessions(**params)
    ind.run(series)
    return ind


def test_default_windows_match_the_specification():
    expected = {
        "asia": ("20:00", "02:00"),
        "london": ("03:00", "08:00"),
        "pre_market": ("08:00", "09:30"),
        "ny_am": ("09:30", "12:00"),
        "or_15": ("09:30", "09:45"),
        "or_30": ("09:30", "10:00"),
    }
    for name, (start, end) in expected.items():
        assert SESSION_DEFAULTS[name]["start"] == start
        assert SESSION_DEFAULTS[name]["end"] == end


def test_session_instances_are_confined_to_their_window():
    # 2025-07-01 00:00 UTC -> 2025-07-02 00:00 UTC (a Tuesday, no DST change)
    start = int(datetime(2025, 7, 1, tzinfo=timezone.utc).timestamp())
    series = make_flat(start, start + 86400, step=15)
    ind = run_sessions(series, pre_market_enabled=True, or_15_enabled=True,
                       or_30_enabled=True, ny_am_enabled=True, asia_enabled=True,
                       london_enabled=True)

    pre = ind.last_complete("pre_market")
    assert pre is not None
    assert pre.open == pre.close == 100.0
    assert pre.high == pytest.approx(100.25) and pre.low == pytest.approx(99.75)
    assert _local(pre.start_ts).strftime("%H:%M") == "08:00"
    assert _local(pre.end_ts).strftime("%H:%M") == "09:30"
    # the session must be closed before its levels are published
    assert pre.complete is True

    or15 = ind.last_complete("or_15")
    or30 = ind.last_complete("or_30")
    assert _local(or15.end_ts).strftime("%H:%M") == "09:45"
    assert _local(or30.end_ts).strftime("%H:%M") == "10:00"
    assert or15.range_points == pytest.approx(0.5)  # flat price, ±0.25 wick

    ny = ind.last_complete("ny_am")
    assert _local(ny.start_ts).strftime("%H:%M") == "09:30"
    assert _local(ny.end_ts).strftime("%H:%M") == "12:00"


def test_asia_session_crosses_midnight_correctly():
    # start one hour before the Asia open (20:00 New York on 2025-07-01)
    day_start = int(datetime(2025, 7, 1, 12, 0, tzinfo=timezone.utc).timestamp())
    series = make_flat(day_start - 8 * 3600, day_start + 13 * 3600, step=15)
    ind = run_sessions(series, asia_enabled=True, pre_market_enabled=False,
                       or_15_enabled=False, or_30_enabled=False, ny_am_enabled=False,
                       london_enabled=False)
    asia = ind.by_name["asia"]
    assert len(asia) == 2

    # the series begins at 00:00 New York, which still belongs to the session
    # opened the *previous* evening
    inst = asia[0]
    assert _local(inst.start_ts).strftime("%Y-%m-%d %H:%M") == "2025-06-30 20:00"
    assert _local(inst.end_ts).strftime("%Y-%m-%d %H:%M") == "2025-07-01 02:00"
    assert inst.end_ts - inst.start_ts == 6 * 3600
    assert _local(inst.end_ts).date() > _local(inst.start_ts).date()
    # only the post-midnight half is inside the data (00:00 -> 02:00 = 2h of 15s bars)
    assert inst.bars == 2 * 3600 // 15
    assert inst.complete

    # the next instance opens at 20:00 on 2025-07-01 and is still running
    nxt = asia[1]
    assert _local(nxt.start_ts).strftime("%Y-%m-%d %H:%M") == "2025-07-01 20:00"
    assert not nxt.complete


def test_dst_spring_forward_keeps_local_hours():
    """2025-03-09: New York switches from EST (-5) to EDT (-4) at 02:00."""
    start = int(datetime(2025, 3, 8, 0, 0, tzinfo=timezone.utc).timestamp())
    series = make_flat(start, start + 3 * 86400, step=15)
    ind = run_sessions(series, pre_market_enabled=True, or_15_enabled=False,
                       or_30_enabled=False, ny_am_enabled=False, asia_enabled=False,
                       london_enabled=False)
    instances = [i for i in ind.by_name["pre_market"] if i.complete]
    days = {}
    for inst in instances:
        d = _local(inst.start_ts)
        days.setdefault(d.strftime("%Y-%m-%d"), []).append(inst)
        assert d.strftime("%H:%M") == "08:00", "local start must stay 08:00 across DST"
    # 08:00 EST is 13:00 UTC, 08:00 EDT is 12:00 UTC
    est_day = days["2025-03-08"][0]
    edt_day = days["2025-03-10"][0]
    assert _local(est_day.start_ts).utcoffset().total_seconds() == -5 * 3600
    assert _local(edt_day.start_ts).utcoffset().total_seconds() == -4 * 3600
    assert est_day.start_ts % 3600 == 0 and edt_day.start_ts % 3600 == 0
    assert (est_day.start_ts // 3600) % 24 == 13  # 13:00 UTC
    assert (edt_day.start_ts // 3600) % 24 == 12  # 12:00 UTC


def test_dst_fall_back_keeps_local_hours():
    """2025-11-02: New York switches from EDT (-4) to EST (-5)."""
    start = int(datetime(2025, 11, 1, 0, 0, tzinfo=timezone.utc).timestamp())
    series = make_flat(start, start + 3 * 86400, step=15)
    ind = run_sessions(series, pre_market_enabled=True, or_15_enabled=False,
                       or_30_enabled=False, ny_am_enabled=False, asia_enabled=False,
                       london_enabled=False)
    instances = [i for i in ind.by_name["pre_market"] if i.complete]
    by_day = {}
    for inst in instances:
        by_day[_local(inst.start_ts).strftime("%Y-%m-%d")] = inst
        assert _local(inst.start_ts).strftime("%H:%M") == "08:00"
    assert _local(by_day["2025-11-01"].start_ts).utcoffset().total_seconds() == -4 * 3600
    assert _local(by_day["2025-11-03"].start_ts).utcoffset().total_seconds() == -5 * 3600


def test_levels_are_provisional_until_the_session_closes():
    """A strategy must not see the final High/Low while the session is running."""
    start = int(datetime(2025, 7, 1, 12, 0, tzinfo=timezone.utc).timestamp())  # 08:00 NY
    series = make_flat(start, start + 3 * 3600, step=15, price=100.0)
    ind = TradingSessions(pre_market_enabled=True, or_15_enabled=False, or_30_enabled=False,
                          ny_am_enabled=False, asia_enabled=False, london_enabled=False)
    ctx_series = series
    ind.run(ctx_series)
    # the pre-market instance closes at 09:30 NY; its state becomes "complete" then
    inst = ind.by_name["pre_market"][0]
    assert inst.complete
    close_events = [e for e in ind.get_events() if e.type == "session_end"]
    assert close_events
    assert close_events[0].meta["session"] == "pre_market"
    # before that bar, last_complete() returns nothing
    ind2 = TradingSessions(pre_market_enabled=True, or_15_enabled=False, or_30_enabled=False,
                           ny_am_enabled=False, asia_enabled=False, london_enabled=False)
    from backend.indicators.base import IndicatorContext
    ind2.initialize(IndicatorContext("MNQ", "15s"))
    for i in range(0, 30):
        ind2.on_bar(series.bar(i), ind2.ctx)
        assert ind2.last_complete("pre_market") is None
        assert ind2.final_high("pre_market") is None


def test_sweep_is_recorded_after_the_session_closed():
    """High/low taken after the close -> swept_at timestamp on the sweeping bar."""
    from backend.core.types import Bar
    from backend.indicators.base import IndicatorContext

    start = int(datetime(2025, 7, 1, 12, 0, tzinfo=timezone.utc).timestamp())  # 08:00 NY
    ind = TradingSessions(pre_market_enabled=True, or_15_enabled=False, or_30_enabled=False,
                          ny_am_enabled=False, asia_enabled=False, london_enabled=False)
    ind.initialize(IndicatorContext("MNQ", "15s"))
    t = start
    price = 100.0
    # 08:00 -> 09:29: flat at 100 (session high = 100.25, low = 99.75)
    for _ in range(90 * 4):
        ind.on_bar(Bar(t, price, price + 0.25, price - 0.25, price, 1), ind.ctx)
        t += 15
    inst = ind.by_name["pre_market"][0]
    inst.close = 100.0
    # first bar after the close (09:30) trades above the session high and closes back below
    ind.on_bar(Bar(t, 100.0, 101.0, 99.9, 100.1, 1), ind.ctx)
    assert inst.high_swept_at == t
    assert inst.high_state == "swept"
    sweeps = [e for e in ind.get_events() if e.type == "sweep"]
    assert sweeps and sweeps[0].meta["side"] == "high"
    assert sweeps[0].direction == "bullish"


def test_level_line_stops_on_first_contact():
    """A session level line is cut as soon as price trades at the level.

    A touched-but-not-swept level must stop at the touching bar (it used to keep
    extending to the right forever); an untouched level keeps extending.
    """
    from backend.core.types import Bar
    from backend.indicators.base import IndicatorContext

    start = int(datetime(2025, 7, 1, 12, 0, tzinfo=timezone.utc).timestamp())  # 08:00 NY
    ind = TradingSessions(pre_market_enabled=True, or_15_enabled=False, or_30_enabled=False,
                          ny_am_enabled=False, asia_enabled=False, london_enabled=False)
    ind.initialize(IndicatorContext("MNQ", "15s"))
    t = start
    for _ in range(90 * 4):
        ind.on_bar(Bar(t, 100.0, 100.25, 99.75, 100.0, 1), ind.ctx)
        t += 15
    # the first bar after the window closes the session (inside the range)
    ind.on_bar(Bar(t, 100.0, 100.1, 99.9, 100.0, 1), ind.ctx)
    t += 15
    inst = ind.by_name["pre_market"][0]
    assert inst.complete

    # bar after the close: touches the high exactly (no sweep), low untouched
    touch_ts = t
    ind.on_bar(Bar(t, 100.0, 100.25, 100.0, 100.1, 1), ind.ctx)
    t += 15
    ind.on_bar(Bar(t, 100.1, 100.2, 100.0, 100.15, 1), ind.ctx)
    assert inst.high_touched_at == touch_ts and inst.high_swept_at is None
    assert inst.low_touched_at is None and inst.low_swept_at is None

    lines = {v["id"]: v for v in ind.get_visuals() if v["type"] == "horizontalLine"}
    hi = lines[f"session:pre_market:{inst.start_ts}:high"]
    lo = lines[f"session:pre_market:{inst.start_ts}:low"]
    assert hi["endTime"] == touch_ts and not hi["extendRight"]
    assert lo["endTime"] is None and lo["extendRight"]

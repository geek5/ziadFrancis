"""Generic JSON visual protocol between the Python indicator engine and the
Lightweight Charts frontend.

The frontend knows nothing about indicators: it only renders *primitives*
(rectangles, horizontal lines, markers, ...).  A brand new Python indicator
therefore becomes visible in the Viewer without touching any TypeScript file,
as long as it emits the element types below.
"""
from __future__ import annotations

from typing import Any, Literal

VisualType = Literal[
    "rectangle", "sessionBox", "horizontalLine", "verticalLine", "trendLine",
    "polyline", "label", "marker", "arrow", "circle", "indicatorSeries",
    "candleColor", "riskRewardBox",
]

# severity ordering used when two indicators fight over the same candle colour
VISUAL_Z_ORDER = {
    "sessionBox": 0, "rectangle": 1, "indicatorSeries": 2, "riskRewardBox": 3,
    "horizontalLine": 4, "trendLine": 4, "verticalLine": 4, "polyline": 4,
    "circle": 5, "arrow": 6, "marker": 7, "label": 8, "candleColor": 9,
}

REQUIRED_FIELDS = ("id", "indicatorId", "type", "timeframe", "instrument")


def visual(
    vtype: str,
    indicator_id: str,
    instrument: str,
    timeframe: str,
    wid: str,
    *,
    start: int | None = None,
    end: int | None = None,
    available_at: int | None = None,
    visible_from: int | None = None,
    visible_to: int | None = None,
    status: str = "active",
    style: dict | None = None,
    **fields: Any,
) -> dict:
    """Build a protocol element with the mandatory keys populated."""
    el = {
        "id": wid,
        "indicatorId": indicator_id,
        "type": vtype,
        "instrument": instrument,
        "timeframe": timeframe,
        "startTime": start,
        "endTime": end,
        "availableAt": available_at if available_at is not None else start,
        "visibleFrom": visible_from if visible_from is not None else start,
        "visibleTo": visible_to,
        "status": status,
        "style": style or {},
        "extendRight": fields.pop("extendRight", False),
    }
    el.update(fields)
    return el


def z_order(el: dict) -> int:
    return VISUAL_Z_ORDER.get(el.get("type", ""), 5)


def rgba(hex_color: str, alpha: float) -> str:
    h = hex_color.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return f"rgba({r},{g},{b},{alpha:.3f})"

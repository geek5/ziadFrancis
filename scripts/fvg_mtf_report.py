"""Build the comparative report of the FVG 5m + CHoCH 1m study.

    PYTHONPATH=$PWD python3 scripts/fvg_mtf_report.py

Reads ``results/fvg_mtf_study/*.json`` and writes:

* ``summary.csv``          one row per configuration (full / IS / OOS)
* ``equity_curves.csv``    cumulative equity of every configuration
* ``report.json``          the same numbers, machine readable
* ``report.md``            the written comparative report
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results" / "fvg_mtf_study"
INITIAL = 10_000.0

COLUMNS = [
    "name", "phase", "group", "trades", "wins", "losses", "winRate", "grossProfit",
    "grossLoss", "net", "profitFactor", "maxDD", "avgTrade", "expectancyR",
    "sharpe", "sortino", "recovery", "maxConsecLosses", "maxConsecWins",
    "avgDurationMin", "commission",
]


def load() -> list[dict]:
    rows = []
    for f in sorted(OUT.glob("*.json")):
        if f.name in ("report.json", "combos.json"):
            continue
        try:
            rows.append(json.loads(f.read_text()))
        except Exception:
            continue
    return rows


def main() -> None:
    runs = [r for r in load() if "all" in r]
    runs.sort(key=lambda r: (r.get("phase") or 0, r["name"]))

    # ── summary.csv ───────────────────────────────────────────────────────
    with (OUT / "summary.csv").open("w", newline="") as fh:
        w = csv.writer(fh)
        head = COLUMNS[:3] + [f"all_{c}" for c in COLUMNS[3:]] \
            + [f"is_{c}" for c in ("trades", "net", "profitFactor", "maxDD", "expectancyR")] \
            + [f"oos_{c}" for c in ("trades", "net", "profitFactor", "maxDD", "expectancyR")]
        w.writerow(head)
        for r in runs:
            w.writerow([r["name"], r["phase"], r.get("group")] +
                       [r["all"].get(c) for c in COLUMNS[3:]] +
                       [r["is"].get(c) for c in ("trades", "net", "profitFactor", "maxDD", "expectancyR")] +
                       [r["oos"].get(c) for c in ("trades", "net", "profitFactor", "maxDD", "expectancyR")])

    # ── equity curves ─────────────────────────────────────────────────────
    with (OUT / "equity_curves.csv").open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["name", "trade_index", "exitTime", "equity", "drawdown"])
        for r in runs:
            eq = INITIAL
            peak = INITIAL
            for i, t in enumerate(r["trades"], start=1):
                eq += t["dollars"]
                peak = max(peak, eq)
                w.writerow([r["name"], i, t["exitTime"], round(eq, 2), round(peak - eq, 2)])

    (OUT / "report.json").write_text(json.dumps(
        [{k: v for k, v in r.items() if k != "trades"} for r in runs], indent=1))
    print(f"{len(runs)} runs -> summary.csv / equity_curves.csv / report.json")


# ── markdown report ───────────────────────────────────────────────────────
def _f(v, nd=2):
    if v is None:
        return "—"
    if isinstance(v, float):
        return f"{v:,.{nd}f}"
    return str(v)


def table(rows: list[dict], title: str) -> str:
    out = [f"### {title}", "",
           "| configuration | trades | win% | net $ | PF | max DD $ | exp. R | Sharpe | "
           "IS net $ | OOS net $ | OOS PF | OOS trades |",
           "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for r in rows:
        a, i, o = r["all"], r["is"], r["oos"]
        out.append("| {} | {} | {} | {} | {} | {} | {} | {} | {} | {} | {} | {} |".format(
            r["name"], a["trades"], _f(a["winRate"] * 100, 1), _f(a["net"]),
            _f(a["profitFactor"], 3), _f(a["maxDD"]), _f(a["expectancyR"], 3),
            _f(a["sharpe"], 2), _f(i["net"]), _f(o["net"]),
            _f(o["profitFactor"], 3), o["trades"]))
    return "\n".join(out) + "\n"


def write_markdown(runs: list[dict]) -> None:
    by_name = {r["name"]: r for r in runs}
    base = [by_name[n] for n in ("base_fresh_rr1", "base_fresh_rr2",
                                 "base_touched_rr1", "base_touched_rr2") if n in by_name]
    phase2 = [r for r in runs if r.get("phase") == 2]
    phase3 = [r for r in runs if r.get("phase") == 3]
    sens = [r for r in runs if r.get("phase") == 5]

    parts = ["# FVG 5m + CHoCH 1m — rapport comparatif", ""]
    parts.append(table(base, "Phase 1 — baselines (aucun filtre optionnel)"))
    for g in ("base_fresh_rr1", "base_fresh_rr2", "base_touched_rr1", "base_touched_rr2"):
        rows = [r for r in phase2 if r.get("group") == g]
        if rows:
            parts.append(table(rows, f"Phase 2 — filtres individuels sur {g}"))
    if phase3:
        parts.append(table(phase3, "Phase 3 — combinaisons de filtres"))
    if sens:
        parts.append(table(sens, "Phase 5 — sensibilité (swing length)"))
    (OUT / "report.md").write_text("\n".join(parts) + "\n")


def main2() -> None:
    main()
    runs = [r for r in load() if "all" in r]
    write_markdown(runs)
    print("report.md written")


if __name__ == "__main__":
    main2()

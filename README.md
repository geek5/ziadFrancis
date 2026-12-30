# Smart Money Lab — backtesting & chart analysis platform

A trading platform to write, test, visualise and compare algorithmic strategies on
historical data, built for **ICT / Smart Money Concepts / Wyckoff** strategies.

* **Python** is the single source of truth: indicators, signals, orders and results.
* **TypeScript** only draws and interacts — it knows nothing about indicators.
* The same indicator instance feeds the **Backtester**, the **Viewer** and the **Replay**.

```
Historical Data → Indicator Engine → Strategy Engine → Risk Manager
                → Execution Engine → Results Manager → REST API / WebSocket
                                                     ↓
                        Viewer · Dashboard · Trade Explorer · Replay · Optimizer
```

## Layout

```
backend/
  api/            FastAPI app, schemas, job manager, websocket progress
  core/           config, timeframes, timezone helpers, bar types, visual protocol
  data/           providers (CSV/CCXT), loaders (DuckDB + Parquet), resampling
  indicators/     base, registry, sessions, market_structure, bigbeluga, fvg,
                  volume_imbalance, order_blocks, liquidity, swings,
                  premium_discount, momentum (ATR/EMA/VWAP)
  strategies/     SDK, registry, session_liquidity (reference strategy)
  execution/      orders, position, simulator, prop-firm rules
  backtesting/    chronological engine + multi-timeframe aggregation
  replay/         step-by-step replay engine
  optimization/   grid search, IS/OOS, walk-forward, Monte-Carlo, cost sensitivity
  results/        statistics, SQLite metadata, CSV/JSON/Parquet exports
  tests/          pytest suite (110 tests)
frontend/
  app/            Next.js App Router pages (Viewer, Backtests, Trades, Replay, Optimizer)
  components/     chart, indicators, dashboard, trades
  renderers/      generic renderer for the JSON visual protocol
  lib/, types/    API client, time helpers, shared contracts
data/             raw CSV (source) + parquet/ (converted, partitioned)
results/          one folder per backtest + platform.sqlite
```

## Quick start

```bash
# 1. dependencies
pip install fastapi uvicorn numpy pandas duckdb pyarrow pydantic httpx
cd frontend && npm install && cd ..

# 2. convert the raw CSV to partitioned Parquet (once)
python -c "from backend.data.loaders.ingest import convert_instrument; \
           print(convert_instrument('MNQ','15s').to_dict())"

# 3. backend
uvicorn backend.api.main:app --port 8000

# 4. frontend (port 3100)
cd frontend && npm run dev        # http://127.0.0.1:3100

# 5. tests
pytest -q
```

`docker-compose.yml` starts the same two services.

## Data manager

* Raw CSV columns: `time,open,high,low,close,volume,vol_bid,vol_ask,trades,...`
* Source timezone is configurable (`TP_SOURCE_TZ`, default `America/Chicago` — verified
  against the CME session break: files run 17:00 → 15:59:45 Chicago time).
* Timestamps are stored in **UTC epoch seconds**; every session rule uses
  **America/New_York**, including DST transitions.
* Duplicates, invalid OHLC and empty bars are dropped; missing-bar count is reported.
* Aggregation only ever goes *up*: `15s → 1m, 3m, 5m, 15m, 30m, 1h, 4h, 1D, 1W`.
  A finer timeframe is **never** fabricated (`ResampleError`).
* DuckDB queries the Parquet partitions; 4.2 M MNQ 15s candles load in ~1 s.

## Indicator engine

Every indicator implements `initialize / on_bar / get_state / get_events / get_visuals`
and registers itself automatically. Available:

| id | what |
|---|---|
| `sessions` | Asia, London, Pre-market, NY AM, OR15, OR30 — OHLC, mid, range, volume, extreme times, liquidity state, sweep times |
| `market_structure` | swings, BOS, CHoCH, CISD, liquidity sweeps |
| `bigbeluga` | BigBeluga Smart Money Concepts 1.0.0 (MPL-2.0, © BigBeluga) port: structure, sweeps, OB, FVG, candle colouring |
| `fvg` | Fair Value Gap + Inverse FVG |
| `volume_imbalance` | body-to-body gap (distinct from FVG) |
| `order_blocks` | order blocks + breaker blocks |
| `liquidity_sweeps` | sweeps of confirmed swing points |
| `equal_highs_lows` | equal high/low pools and their sweep |
| `swings` | HH/HL/LH/LL labels |
| `premium_discount` | dealing range, equilibrium, premium/discount, OTE |
| `atr`, `ema`, `vwap` | volatility / trend / volume filters |

### Definitions (kept strictly separate)

* **Swing** — bar `i` whose high (low) is the extremum of `i-L … i+L`; **published only at `i+L`**.
* **BOS** — candle **close** beyond the last confirmed swing *with* the trend.
* **CHoCH** — candle **close** beyond the last confirmed swing *against* the trend.
* **CISD** — close through the open of the origin candle of the last impulse leg;
  it is an event of its own and never reported as a structure break.
* **Sweep** — a wick beyond a level with a close back inside.
* **Volume Imbalance** — gap between two **bodies** with overlapping wicks,
  whereas a **FVG** is a gap between two **wicks** (3-candle pattern).

### Session parameters

Per session: enable, start/end, colour, opacity, levels, line extension
(none / first contact / first sweep / N hours) and labels.
Provisional values are flagged `status: "provisional"`; the **final** High/Low is only
readable through `final_high()` / `final_low()` once the session has closed.

## Visual protocol

The backend emits flat JSON primitives; the frontend renders them generically
(`frontend/renderers/overlay.ts`):

`rectangle · sessionBox · horizontalLine · verticalLine · trendLine · polyline ·
label · marker · arrow · circle · indicatorSeries · candleColor · riskRewardBox`

Each element carries `id`, `indicatorId`, `instrument`, `timeframe`, coordinates,
style, `availableAt`, visibility window and `status` (active / mitigated / invalidated).
A new Python indicator therefore appears in the Viewer **without any TypeScript change**.
Candle-colour conflicts are resolved by `candlePriority`.

## Strategy SDK

```python
class MyStrategy(BaseStrategy):
    id = "my_strategy"
    INDICATORS = {"structure": {"id": "market_structure", "params": {"swing_length": 5}}}
    PARAMS = {"risk_reward": {"default": 1.0, "type": "number", "label": "RR"}}

    def on_bar(self, bar, ctx):
        structure = ctx.indicator("structure")
        sessions = ctx.indicator("sessions")
        if sessions.was_swept("pre_market", side="low") and structure.has_bullish_choch():
            ctx.buy(stop_loss=bar.l - 2 * 0.25, meta={"rr": self.params["risk_reward"]})
```

`ctx` exposes indicators, orders (market/limit/stop), position management, params,
`ctx.note()`, `ctx.ignore()` (why a signal was skipped) and `ctx.annotate()`.
The registry auto-discovers strategies and builds the dashboard forms from `PARAMS`.

### Reference strategy — Session Liquidity Sweep + CHoCH

State machine: `WAITING_FOR_SWEEP → LIQUIDITY_SWEPT → WAITING_FOR_CHOCH →
CHOCH_CONFIRMED → ENTRY_PENDING → POSITION_OPEN → POSITION_CLOSED`.

* Watches the final High/Low of the Pre-market, OR15 and OR30 sessions (Asia/London optional).
* Buys when a closed session's low is swept and a **bullish CHoCH** is confirmed;
  sells symmetrically on the high side.
* Entry = market order filled at the **open of the next candle**.
* Stop = the last relevant swing (the low the CHoCH broke away from) ± a tick buffer.
* Take profit = `risk_reward × risk`, computed on the **fill price** (`meta.rr`).
* Records every liquidity level taken, without duplicating trades.

Tunable: sessions, structure length, CHoCH/CISD, max trades per session, max delay
after sweep, SL buffer, RR, fixed TP, min/max SL, entry cutoff, force-close hour,
FVG filter, MTF filter, volatility filter, trend filter.

## Execution engine

Market/limit/stop orders, long & short, SL/TP, break-even, trailing stop, partial exits,
position sizing, tick size, point value, commissions, slippage, spread, several
contracts, gap handling. Same-bar SL & TP use a configurable policy
(`sl_first` — conservative — by default). Gaps fill **at the gap price**.
Prop-firm rules are generic and configurable: daily loss limit, max drawdown,
trailing drawdown, profit target, max position size, consistency rule, scaling.

## Backtesting engine

Chronological and event-driven, multi-timeframe (higher timeframes published only when
closed), reproducible, with progress and cancellation, warm-up, saved results and
comparison. **No look-ahead**: a candle's high/low/close is only visible after its close,
pivots only after confirmation, and entries execute on the next bar's open.

## Results manager

Config, indicator/strategy versions, data fingerprint, trades, ignored signals,
structure events, visuals, equity curve, statistics, simulation assumptions.
Exports: JSON, CSV, Parquet.

Statistics: net/gross profit, win rate, profit factor, expectancy, average win/loss,
max drawdown, Sharpe (when enough days exist), R-multiple distribution, monthly table,
calendar, per session, per direction, per exit reason. **Gross and net (after costs)
are always shown separately.** Filters: instrument, strategy, period, session, weekday,
hour, direction, signal type, R.

## REST API

```
GET  /api/instruments              GET  /api/timeframes        GET /api/candles
GET  /api/indicators               GET  /api/indicators/{id}   POST /api/indicators/calculate
GET  /api/strategies               GET  /api/strategies/{id}
POST /api/backtests                GET  /api/backtests         GET  /api/backtests/{id}
GET  /api/backtests/{id}/trades    .../statistics  .../visuals  .../events  .../equity
POST /api/backtests/{id}/cancel    WS   /ws/backtests/{jobId}
POST /api/optimizations            GET  /api/optimizations/{id}
POST /api/replay                   POST /api/replay/{id}/step  GET /api/replay/{id}/state
```

## Frontend

* **Viewer** — candles, timeframe/instrument selectors, date jump, progressive history
  loading, indicator list with auto-generated parameter forms, overlay toggles, candle colours.
* **Backtests** — strategy form derived from the registry, background run, saved list.
* **Dashboard** — stat grid, equity + drawdown chart, R distribution, monthly and
  per-session tables; trade explorer with filters, previous/next, risk-reward box,
  SL/TP and liquidity-level overlays.
* **Replay** — play/pause/step/speed, start date, indicators, optional auto strategy;
  elements whose `availableAt` is in the future are never sent.
* **Optimizer** — JSON grid, metric selector, in-sample/out-of-sample, walk-forward,
  Monte-Carlo, cost sensitivity, sortable table and heatmap, overfitting warnings.

## Tests

```
pytest -q        # 110 tests, ~9 s
```

Covers: OHLCV aggregation, forbidden finer timeframes, midnight-crossing sessions,
DST spring-forward / fall-back, BOS/CHoCH/CISD, FVG vs Volume Imbalance, liquidity
sweeps, equal highs/lows, order execution, SL/TP policy, gaps, commissions, PnL,
break-even, partial exits, prop rules, statistics and drawdown, **no look-ahead**
(prefix vs full series for every indicator and for the whole backtest), and
**Viewer ↔ Strategy ↔ Replay consistency** (indicator state and events are identical).

## Honest results

The reference strategy run on real MNQ 15s data (2025-06-30 → 2025-09-30, 137 trades)
produces a **negative** result with the default parameters (net −$406, PF 0.95,
49.6 % win rate, 1:1 RR). Nothing here is fabricated: the numbers come from the actual
historical files, and the optimizer exists precisely to explore whether a better
parameter set survives out-of-sample.

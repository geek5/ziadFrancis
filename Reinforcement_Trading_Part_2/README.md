# XAUUSD M1 → RL-ready feature + bracket-trading pipeline

This project is built for MT4/MT5-style XAUUSD minute data such as:

```csv
Time (EET),Open,High,Low,Close,Volume
2020.01.09 01:00:00,1557.152,1557.452,1555.202,1555.302,0.045
```

It gives you a complete research pipeline:

1. Load and validate raw M1 data.
2. Parse broker/EET time safely.
3. Resample M1 execution data into M5/M15 decision bars.
4. Build causal stationary features normalized by ATR/price.
5. Visualize candles, indicators, volatility, sessions, feature correlations, trades, equity, and drawdown.
6. Tune a simple trend-following baseline on train/validation splits while keeping the test split sealed.
7. Optionally train PPO with a `MultiDiscrete([direction, SL bucket, TP/R bucket])` action space.
8. Validate with **walk-forward** cross-validation (rolling out-of-sample windows) rather than a single train/val split.
9. Reveal the test split only once via `final_holdout_eval.py` after the model is frozen.

## Quick start

```bash
pip install -r requirements.txt
```

**Data source** (`config.py` → `data_source`):

- `"dukascopy"` (default): monthly CSVs written by
  `pine indicateurs/backtest/download_dukascopy.py --markets XAUUSD --start 2012-01-01`,
  read from `dukascopy_dir`. Prices are mid by default, so keep `price_is_bid = False`.
- `"questdb"`: `bars_dukascopy_cfd_1m_xauusd` on the QuestDB PC, via `lgbm_edge/qdb.py`
  (read-only, cached in `data/qdb_cache/`).
- `"csv"`: a single MT4/MT5 file at `csv_path` (set `price_is_bid = True` for a Bid file).

For the `"csv"` source, put your full file here (the long Bid history is the primary dataset; the short
Ask file is kept as a fast smoke-test fallback — switch between them in `config.py`):

```text
data/XAUUSD_1 Min_Bid_2003.05.05_2026.05.31.csv   # primary (~23 years)
data/XAUUSD_1 Min_Ask_2020.01.09_2026.01.15.csv   # smoke-test fallback (~6 years)
```

Then run:

```bash
python run_pipeline.py
```

This keeps the test split sealed and writes validation-only artifacts, including
a `walk_forward_baseline.csv` showing baseline stability across the rolling folds.

Train the RL agent with walk-forward validation (one model per fold, aggregate
out-of-sample report; the final fold is saved as the production model):

```bash
python train_ppo.py            # == train_ppo.train_walk_forward()
```

When you are ready for the one-time holdout reveal, run:

```bash
python final_holdout_eval.py
```

Or open:

```text
notebooks/XAUUSD_RL_Pipeline_Demo.ipynb
```

## Important defaults

- `SOURCE_TZ = Europe/Helsinki`, because many brokers label server time as EET/EEST.
- MT4/MT5 M1 timestamps are treated as candle-open timestamps and shifted to candle-close timestamps before resampling/backtesting.
- `DECISION_TIMEFRAME = H1`, while M1 is retained for intrabar TP/SL simulation.
- Features are causal and mostly stationary: ATR-normalized distances, ratios, session flags, candle shape ratios.
- The observation set is **25 features**. Four redundant ones were dropped in the 2026-06-02 collinearity audit (`rsi_centered`, `roc5_atr`, `body_atr`, `ema50_slope5_atr`); each was |r| ≥ 0.96 with a retained feature (two were exact duplicates). The underlying `ema20/50/200` columns are still computed for the baselines and charts.
- With `use_phl_features = True` (default since 2026-10-31) the observation gets **6 more features (31 in total)**
  from the Pine "Protected Highs & Lows" indicator (`phl_features.py`, port in `protected_hl.py`):
  `phl_trend` (+1 protected low active / −1 protected high active), `phl_dist_atr` (distance to the active
  protected level in ATR), `phl_leg_pos` (position in the current leg: 0 = on the level, 1 = on the leg extreme;
  0.214 = 78.6 % retracement), `phl_since_flip`, `phl_ratchet_recent` and `phl_trend_htf` (same indicator on H4,
  `phl_htf`). Pivots 5/5 and lookback 1500 as in the Pine script (`phl_left`, `phl_right`, `phl_lookback`).
  All values are causal (the leakage check covers them). Set `use_phl_features = False` to train on the original
  25 features and compare. Models trained before this change expect 25 features: retrain them.
- With `use_pine_features = True` (default since 2026-10-31) the observation also gets **34 features (65 in total)**
  built from the detection logic of the scripts in `pine indicateurs` (`pine_features.py`, table of which script
  feeds which column at the top of the file): FVG / iFVG / breakaway gap (decision TF, H4, daily), LuxAlgo order
  blocks (decision TF, H4), Asia / London session highs-lows and sweeps, MSS after sweep + displacement, turtle soup,
  Donchian 20/55, NR7, capitulation shock z-score, session RSI crosses and divergences, session VWAP z-score and
  relative volume, Al Brooks second entries, position in the previous candle. Not ported: `breakout_oi_strategy`
  (needs crypto open interest). All causal (leakage check).
- `run_walk_forward_pine.py <dukascopy_dir> <steps_per_fold> [step_months]` runs the sliding walk-forward with all features.
- With `use_context_features = True` the observation also gets **12 context features (77 in total)**
  (`context_features.py`): previous day / week high-low distances, position in today's range, 24- and 120-bar
  returns, ADX, Kaufman efficiency ratio, volatility percentile, distance to round numbers (`round_step`),
  return autocorrelation.
- Pine features can be switched on by family with `pine_groups` (`fvg`, `ob`, `session`, `structure`, `turtle`,
  `rsi`, `vwap`, `price_action`; `None` = all).
- `ablation.py <dukascopy_dir> [steps_per_fold] [start]` trains one sliding walk-forward per feature family
  (base, base + Protected H/L, base + each Pine family, base + context, all) with the same budget and seed, and
  writes `ablation/ablation_summary.csv` (out-of-sample test windows only).

- **Sliding-window walk-forward** (`train_ppo.train_sliding_walk_forward`, the default `python train_ppo.py` entry point) is the realistic validator: each fold trains on `sliding_train_years` (5y), selects its checkpoint on the next `sliding_val_months` (6m), and is judged out-of-sample on the following `sliding_test_months` (6m); the window then slides `sliding_step_months` (6m) and repeats. This simulates *retraining every 6 months and trading the next 6 months live*. Every fold's test window is stitched into one continuous out-of-sample equity curve (`models/sliding_oos_equity.csv`); the gate runs on the **test** metrics. Because every train window is the same length, equal timesteps per fold = equal passes. ~35 folds over the 23y dataset (raise `sliding_step_months` to reduce).
- **Block walk-forward** (`train_ppo.train_walk_forward`; `config.py`: `n_walk_forward_folds`, `walk_forward_anchored`, `test_frac`) is the alternative: it seals the last `test_frac` of bars and rolls `n_folds` train→val windows over the rest. `test_frac == 1 - train_frac - val_frac`, so the sealed holdout matches the single-split test exactly.
- When TP and SL are both inside the same M1 candle, the simulator assumes SL first. This is deliberately pessimistic.
- Position size is fixed-fractional risk-based; the RL agent controls direction and bracket shape, not size.
- `run_pipeline.py` now performs a temporal train/validation/test split, tunes on train/val, and keeps test sealed by default.
- `training_diagnostics.py` and `train_ppo.py` also keep the test split sealed by default.
- RL rewards are normalized by risk budget rather than raw cash PnL, which is materially more stable for PPO.

## Files

- `config.py`: all main parameters.
- `data_loader.py`: CSV parsing, timezone handling, validation, resampling.
- `features.py`: causal indicators and stationary feature matrix.
- `phl_features.py`, `protected_hl.py`: Protected Highs & Lows indicator and its observation features.
- `pine_features.py`: features from the other Pine scripts.
- `context_features.py`: classic context features.
- `ablation.py`: one training run per feature family.
- `leakage_checks.py`: simple future-append stability test.
- `env_bracket.py`: Gymnasium-compatible bracket trading environment.
- `baselines.py`: random and EMA/ATR rule policies.
- `evaluate.py`: metrics, trade-log summary, drawdown.
- `visualize.py`: Plotly visualization functions.
- `train_ppo.py`: optional PPO training scaffold.
- `run_pipeline.py`: one-command pre-test pipeline with validation-only outputs.
- `final_holdout_eval.py`: explicit one-time holdout evaluation entry point.
- `notebooks/XAUUSD_RL_Pipeline_Demo.ipynb`: guided notebook.

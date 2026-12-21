# Does the wavelet reversal entry beat random entry after fees?

**Research only.** This study runs separately from the dgbit package and CI.
It makes no trading recommendation.

The results apply to the predictor at [`5456bd56`](https://github.com/cryptuon/dgbit/blob/5456bd5682cb512b9337296afe93eabc6539b799/dgbit-api/shared/python/dgbit_core/models/predictor.py),
before [#73](https://github.com/cryptuon/dgbit/pull/73). The comparison did
not include the revised default, which uses the finest detail band (`cD1`).

**The default strategy at that revision never entered.** A 60-close window
with `db1` at level 3 produced eight approximation coefficients, but
`PricePredictor.detect_trend_change` required ten. Every score was zero, so
the default strategy and its score-matched random control both stayed flat.
Changing exits alone made no difference. The primary comparison therefore
could not measure an entry advantage.

**All 243 active strategy cases lost money after fees.** The signal lost
less than the median random control in 236 of them. It also closed fewer
trades than the median control in 239. With a cost on each fill, the
difference could reflect turnover. This experiment does not establish that
the signal times entries better at equal exposure or trade count.

## Results

Each row below summarises 27 held-out cases (three pairs, three intervals,
three quarters). The table gives medians of quarterly net returns and the
median within-case difference in percentage points. The difference is
calculated before taking the median. The three inactive rows are omitted
here and included in [comparisons.csv](comparisons.csv).

| Family | Level | Target | Stop | Signal | Random | Paired difference (pp) | Above random median |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| db1 | 2 | 0.2% | 0.5% | -92.81% | -96.44% | +2.60 | 27/27 |
| db1 | 2 | 1% | 0.5% | -57.68% | -66.73% | +5.88 | 27/27 |
| db1 | 2 | 1% | 1% | -42.24% | -47.96% | +5.80 | 25/27 |
| db2 | 2 | 0.2% | 0.5% | -92.17% | -96.29% | +2.92 | 27/27 |
| db2 | 2 | 1% | 0.5% | -59.46% | -66.44% | +5.10 | 27/27 |
| db2 | 2 | 1% | 1% | -43.02% | -46.36% | +5.16 | 24/27 |
| db2 | 3 | 0.2% | 0.5% | -81.95% | -90.50% | +6.17 | 26/27 |
| db2 | 3 | 1% | 0.5% | -48.97% | -61.43% | +11.08 | 27/27 |
| db2 | 3 | 1% | 1% | -36.00% | -43.19% | +8.55 | 26/27 |

Across the active cases the median paired differences were +2.76, +6.96 and
+7.14 percentage points for 1, 15 and 60 minutes respectively. A 0.2% long
target earns 0.002 per unit of entry value before costs. The two fees total
0.001 + 0.001 × 1.002, so even a target hit loses slightly. The cases share
prices and seeds. These are descriptive comparisons without an independence
assumption, significance test or recommendation.

## Protocol and inputs

The [preregistration](https://github.com/cryptuon/dgbit/issues/33#issuecomment-7874303523)
predates the return calculation. The minimum-length check was known at
registration. No parameters were chosen using held-out results.

- Calendar 2023, BTCUSDT, ETHUSDT and SOLUSDT. The V5 endpoint returned
  HTTP 403 here. We reconstructed UTC OHLCV from 116,471,764 trades in
  [Bybit's public spot archives](https://public.bybit.com/spot/).
  The 36 monthly files, fetch dates, checksums, coverage and output hashes
  are in [manifest.json](manifest.json). These candles can differ from V5.
- Trades are ordered by timestamp with file order breaking ties. Empty bins
  are omitted. One-minute series lack 21 BTC, 95 ETH and 4,043 SOL bins.
  The 15-minute and hourly series have no empty bins. Gaps can stretch
  the elapsed time represented by 60 observations.
- Q1 supplies initial history. Each of Q2, Q3 and Q4 starts flat with 10,000
  quote units. Each quarter has its own 60-close warm-up, including the
  current close. At revision `5456bd56`, the predictor used the first
  detail array returned by `wavedec` (the coarsest band). The study used
  that same band. A constant window produced a zero signal.
- On every eligible bar the random control samples a score with replacement
  from all eligible windows in earlier quarters for that configuration.
  Twenty PCG64 streams (seeds 0–19) advance across folds. All three exit
  rules use the same schedules. The strategy has no fitted parameters.
- Both sides use the same [#62 accounting rules](https://github.com/cryptuon/dgbit/pull/62).
  When flat and score > 0.75, spend the score fraction of cash on a single
  long at the close. Check exits from the next candle, stop first on ties.
  Re-entry at an exit candle's close is allowed. Charge 0.1% on each fill
  with zero slippage. Mark open positions at each close including the last.
  No forced liquidation, gap pricing or funding.
- [replays.csv](replays.csv) contains the signal and all 20 controls per
  case. Returns, peak-to-trough marked drawdowns and net win rates are
  fractions. Win rate is blank for zero closed trades. The baseline is the
  median across seeds within the same case. The turnover comparison is a
  diagnostic, separate from the preregistered return comparison.

## Reproduce

Run from the repository root with Python 3.12.10 in a clean virtual
environment. The first preparation downloads the public compressed CSVs
and writes Parquet files under the ignored `research/wavelet_edge/data/`.
No credentials are needed. Allow several GB of local disk space.

```sh
python -m pip install -r research/wavelet_edge/requirements.txt
python -m unittest discover -s research/wavelet_edge
python research/wavelet_edge/run.py --config research/wavelet_edge/config.yaml --prepare
python research/wavelet_edge/report.py
```

Use `report.py` alone for the committed results. Omit `--prepare` to repeat
the simulation from verified Parquet files offline. A changed source or
annual Parquet hash stops the rebuild. The pinned environment was tested on
Windows. Parquet encodings can differ between builds.

For the optional independent check, install dgbit from the
[accounting revision](https://github.com/cryptuon/dgbit/pull/62/commits/5456bd5682cb512b9337296afe93eabc6539b799)
in the same environment after preparing the candles. Run
`python research/wavelet_edge/verify.py`. It compares 8,676 scores with
`PricePredictor` and checks the fast replay against `Backtester` for every
hourly BTCUSDT Q2 variant, both the strategy and seed 0. Score tolerance is
1e-12 and metric tolerance is 1e-10. The main study uses a batch implementation
to avoid recomputing each window for every seed and exit combination.

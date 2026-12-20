# Runnable examples

Run these commands from the repository root in a Python 3.11 or 3.12 virtual
environment. Install the checkout with `python -m pip install -e .`. Example 04
also needs `httpx`, included in `python -m pip install -e ".[dev]"`.

All four examples are backtest or public data workflows. They need no API
keys and place no exchange orders.

| Command | Requirements | What to look for |
| --- | --- | --- |
| `python examples/01_backtest_from_csv.py` | Offline | Moving-average crossover metrics and two Plotly HTML files in `reports/`. Open the chart and metrics files in a browser. |
| `python examples/02_custom_strategy.py` | Offline | Registers `hourly_breakout` in this Python process and prints metrics on the same candles. |
| `python examples/03_fetch_bybit_klines.py` | Access to Bybit testnet | Saves up to 336 closed hourly candles in `reports/btcusdt_1h.csv`. Each run replaces that file and leaves the bundled sample intact. |
| `python examples/04_drive_the_api.py` | `httpx`, local API, backtest worker and worker access to Bybit testnet | Prints a job path, polls its status and reads metrics from the stored result. |

## Try the offline examples

The strategies in 01 and 02 need no model training, so both set
`train_split=0.0`. In 02, the first 12 candles establish a high. The strategy
compares each subsequent close with the highs of the preceding 12 candles.
Including the current high would make a breakout impossible.

[The sample](data/btcusdt_1h_sample.csv) covers 1–14 January 2023 UTC.
It contains 336 hourly BTCUSDT candles built from
[Bybit's public spot trade archive](https://public.bybit.com/spot/BTCUSDT/),
using the daily files `BTCUSDT_2023-01-01.csv.gz` through `BTCUSDT_2023-01-14.csv.gz`.
Trades are ordered by timestamp within each UTC hour. The first, highest,
lowest and last prices form the OHLC values. Volume is the sum of traded BTC.

Example 03 uses the same `timestamp,open,high,low,close,volume` layout, with
UTC hour starts in ascending order. It requests recent testnet prices, so its
values will differ from the archive. After running 03 you can backtest
the new CSV directly with the CLI.

```sh
dgbit backtest run --data reports/btcusdt_1h.csv --strategy ma_crossover --symbol BTCUSDT
```

## Run the API example

Use an API and worker that include the [database and dispatch fixes in
PR #55](https://github.com/cryptuon/dgbit/pull/55). Older versions can return
HTTP 500 or leave a backtest pending even with the worker running.

Start the API and worker with `docker compose up --build api backtest-worker`
and leave them running. For a local Python setup, create the database directory
once and run the API and worker in separate terminals from the same checkout.

```sh
python -c "from pathlib import Path; Path('db').mkdir(exist_ok=True)"
dgbit-api --host 127.0.0.1 --port 8000
```

```sh
dgbit-worker
```

Check that the worker logs `Bybit environment: testnet`. From another terminal,
run `python examples/04_drive_the_api.py`. The POST may wait for the worker, so
the first GET can already show `completed`. If polling stops, use the printed
job path to check the result before submitting again.

See [Troubleshooting](../documentation/docs/guides/troubleshooting.md) for
Bybit errors, missing workers and socket permissions.

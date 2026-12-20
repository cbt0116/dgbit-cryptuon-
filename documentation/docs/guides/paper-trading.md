# Paper trading

`dgbit paper run` simulates one strategy and symbol locally. It uses public
Bybit testnet spot data or a CSV. It has no exchange order path and needs
no API keys. This replaces the old `RealtimeTrader`.

## Replay candles offline

From the repository root after installing dgbit, run

```sh
dgbit paper run --symbol BTCUSDT --strategy ma_crossover --replay dgbit-api/tests/data/ma.csv --no-events --log reports/replay.jsonl
```

Supply one instrument per CSV with UTC `timestamp`, `open`, `high`, `low`,
`close` and `volume` columns, oldest first. Each row is a completed candle.
The symbol option labels the replay. The interval option applies only to streaming.

## Watch public testnet candles

```sh
dgbit paper run --symbol BTCUSDT --interval 1 --strategy ma_crossover --minutes 60 --log reports/paper.jsonl
```

This requires the [confirmed V5 stream handler](https://github.com/cryptuon/dgbit/pull/66).
Use Bybit interval codes such as `1`, `15` or `60` for minutes.
Omit `--minutes` to run until Ctrl+C. The session forces testnet even when
the general Bybit setting is different. A disconnected feed can interrupt
the session. Missing intervals are not backfilled.

## Inspect the session

- The CLI appends a JSON line for every simulated entry and exit and flushes
  immediately. Pick a separate file for each session. No signal means no
  fill records. Stopping leaves any open position without an artificial exit.
  Restarting begins a new portfolio.
- Events use `source=paper`, `trade.entered` or `trade.exited` and the UTC
  candle opening time. The side describes the position. Capital is realised
  cash after fees. It excludes changes in the value of open positions.
- By default a local NNG publisher listens on `tcp://127.0.0.1:15631`.
  Subscribers see new events only. Use `--no-events` for log-only sessions
  or when another session owns the port.

## Fill assumptions

The strategy sees up to 1,000 confirmed candles and needs no training.
Older and duplicate timestamps are ignored. Moving averages wait for their
slow period. One position can be open at a time. The strategy sizes it from
available capital (initially 10,000 quote units, set with `--capital`).
The quantity is the resulting budget divided by the entry fill price.

A signal at the close can first exit on the next candle. The stop wins if
the candle touches both levels. A position can reopen at the exit candle's
close. `--slippage 0.001` moves market entries and stops adversely by 0.1%
and leaves limit targets at their level. The default is zero. Simulated fills
charge 0.1% of each fill's value. The session tracks its own net position
because the adapter records buys and sells separately. Simulated shorts do
not establish that a spot venue allows borrowing. Gaps, funding and partial
fills are outside this model.

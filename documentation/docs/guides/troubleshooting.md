# Troubleshooting

Start with `python examples/01_backtest_from_csv.py` from the repository root.
It needs only an installed checkout and the bundled CSV. If it runs, you can
check the exchange connection and local services separately. The
[examples guide](https://github.com/cryptuon/dgbit/blob/main/examples/README.md)
lists the requirements for each script.

## Bybit rejects a request

Check the response's `retCode` and `retMsg`. A successful HTTP response can
still contain a Bybit error. The Python client may show the code as `ErrCode`
in an `InvalidRequestError`. For REST requests, start with these entries in
the [Bybit V5 error reference](https://bybit-exchange.github.io/docs/v5/error).

| Code | What to check |
| --- | --- |
| `10001` | Check the category, symbol and interval. [Hourly spot klines](https://bybit-exchange.github.io/docs/v5/market/kline) use `category="spot"`, `symbol="BTCUSDT"` and `interval="60"` in pybit. |
| `10002` | Synchronize the clock on the machine making the signed request and check for long delays. |
| `10003` | Check that the key belongs to the environment receiving the request. Testnet, mainnet and demo credentials are separate. |
| `10006` | Pause requests, reduce polling frequency and check for duplicate clients. |

If HTTP fails before Bybit returns a code, inspect the HTTP status and
network connection first. If the public endpoint is unavailable in your
region, the CSV examples still work offline. Remove headers, signatures and
credentials from logs before sharing them.

## The worker says “Missing Bybit credentials”

Older workers checked for credentials before fetching public candles.
The current backtest worker uses public market data and needs no keys.
Check which worker you started, especially if a terminal still has an older
virtual environment active.

```sh
python -c "import dgbit_api; print(dgbit_api.__file__)"
```

If the path points outside your checkout, activate the intended environment
and run `python -m pip install -e .` from the repository root. Restart both
`dgbit-api` and `dgbit-worker`. For Compose, rebuild both services with
`docker compose up --build api backtest-worker`.

## Confirm testnet or mainnet

Check the startup log of **each process** for `Bybit environment: testnet`
or `Bybit environment: mainnet`. The worker makes the backtest data request.
To inspect the effective API setting from the same directory and environment,
print only the flag.

```sh
python -c "from dgbit_api.core.config import settings; print(settings.bybit_testnet)"
```

`True` selects testnet, the default. Set `BYBIT_TESTNET=true` in both
environments and restart the processes after a change. A direct
`BybitDataFetcher(testnet=True)` call, as in example 03, explicitly selects
testnet. See [Configuration](../getting-started/configuration.md) for defaults.

## Backtest returns HTTP 500 or a dispatch warning

If the API log says `No TortoiseContext is currently active`, the request
could not access the database initialized at startup. If the log instead
mentions an unexpected `block` argument to `Req0`, the API failed to connect
to the worker. Both problems are addressed by the
[API and dispatch fixes in PR #55](https://github.com/cryptuon/dgbit/pull/55).
Use a checkout containing those fixes and restart both processes.

## NNG timeout or a job stuck in pending

A `ServiceTimeout` or `pynng.Timeout` means the client could not send or
receive in time. Check the address in the error and the corresponding
service logs. An HTTP response from `/api/health` only confirms that the API
can answer. Start the missing service in a separate terminal.

| Default socket | Command |
| --- | --- |
| `ipc:///tmp/dgbit_commands.ipc` | `dgbit-worker` for backtests |
| `ipc:///tmp/dgbit_data.ipc` | `python -m dgbit_data.service --testnet` for market data |
| `ipc:///tmp/dgbit_strategy.ipc` | `python -m dgbit_services.strategy` for strategy requests |
| `ipc:///tmp/dgbit_execution.ipc` | `python -m dgbit_services.execution --exchange simulated --testnet` for simulated execution |

For backtests, run the API and worker from the same directory so both see
`db/dgbit.db`. Create `db/` first. Check that both use the same
`NNG_COMMAND_ADDRESS`. Compose sets it to `ipc:///tmp/dgbit_cmd.ipc` and
shares the socket and database directories between containers.

If `POST /api/backtests` returns a dispatch warning, keep its `job_id`.
Inspect `GET /api/jobs/{job_uuid}` and the worker logs before retrying.
A timeout can occur while the worker is still processing the request.

## Stale IPC socket or permission denied

On Unix, `ipc:///tmp/dgbit_commands.ipc` refers to the socket file
`/tmp/dgbit_commands.ipc`. Substitute the exact path from the error in these
checks.

```sh
ls -ld /tmp
ls -l /tmp/dgbit_commands.ipc
lsof /tmp/dgbit_commands.ipc
```

If a process owns the socket, use the running service or shut it down
cleanly before restarting it. For a stale socket after a crash, stop the
affected services and confirm that the path is a socket you own and no
process is using it. Remove only that socket, then restart the service.
Avoid wildcard deletion in shared directories.

For permission errors, check that the service can create the socket in its
parent directory and that the client can access it. Run both under the same
user or use a private directory accessible to both. For containers, verify
that both mount the same volume at the socket path.

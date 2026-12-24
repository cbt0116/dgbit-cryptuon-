<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset=".github/assets/banner-dark.svg">
    <img src=".github/assets/banner-light.svg" alt="dgbit: backtest crypto trading strategies on Bybit data and run them via a REST and WebSocket API" width="100%">
  </picture>
</p>

<p align="center">
  <a href="https://github.com/cryptuon/dgbit/actions/workflows/test.yml"><img src="https://github.com/cryptuon/dgbit/actions/workflows/test.yml/badge.svg" alt="Tests"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue" alt="License: MIT"></a>
  <img src="https://img.shields.io/badge/status-alpha-orange" alt="Status: alpha">
  <img src="https://img.shields.io/badge/token-none-lightgrey" alt="Token: none">
  <a href="https://github.com/cryptuon/dgbit/issues?q=is%3Aopen+label%3A%22good+first+issue%22"><img src="https://img.shields.io/github/issues/cryptuon/dgbit/good%20first%20issue?label=good%20first%20issues" alt="Good first issues"></a>
  <a href="https://github.com/cryptuon/dgbit/discussions"><img src="https://img.shields.io/github/discussions/cryptuon/dgbit" alt="Discussions"></a>
  <img src="https://img.shields.io/badge/python-3.11%2B-blue" alt="Python 3.11+">
</p>

<p align="center">
  <a href="https://docs.cryptuon.com/dgbit/">Docs</a> ·
  <a href="https://dgbit.cryptuon.com/">Website</a> ·
  <a href="https://github.com/orgs/cryptuon/projects/1">Roadmap board</a> ·
  <a href="https://github.com/cryptuon/dgbit/discussions">Discussions</a> ·
  <a href="https://github.com/cryptuon/dgbit/releases">Releases</a> ·
  <a href="CONTRIBUTING.md">Contributing</a> ·
  <a href="https://github.com/cryptuon/talent">Talent hub</a>
</p>

## What dgbit is

**dgbit** is a Python framework to backtest crypto trading strategies on Bybit data and run them via a REST and WebSocket API. You write a strategy against one base class, backtest it on historical candles, replay or stream it in a simulated paper session, and drive the whole thing from a FastAPI service, a Vue 3 dashboard, a CLI, or a coding agent. It is for quantitative tinkerers and developers who want a small, readable stack they can run on their own machine; live order execution exists but is gated behind testnet defaults and is not yet safe for real funds.

As more trading systems are operated programmatically, increasingly by agents, the useful layer is an honest one: typed strategies, reproducible backtests and an event stream a human, a cron job or an agent can drive. dgbit makes no return claims.

<p align="center"><img src=".github/assets/terminal.svg" alt="Terminal session: an offline dgbit backtest on the bundled BTCUSDT sample, then the JSON metrics" width="860"></p>

## Status

Alpha (December 2026). What works is verified by the offline test suite (`pytest dgbit-api/tests`).

| | |
|---|---|
| **Works** | Backtester and Plotly reports; built-in strategies and the strategy registry; Bybit V5 market data (klines, tickers, instruments) through pybit 5.x; Bybit V5 order, balance and position calls in `dgbit_data.adapters.bybit` (tested against mocked pybit, not a live account); paper sessions (`dgbit paper run`) with simulated fills; FastAPI job API, operator-token protection for execution routes and WebSocket streams, and the NNG service bus primitives |
| **In progress** | `dgbit_services/execution.py` still uses the pre-V5 pybit API and needs porting to the V5 adapter; [per-order quantity and notional limits](documentation/docs/api/rest-api.md#order-limits) exist but are off by default and do not track portfolio exposure; the remaining REST routes are accessible without a token, so keep the API on localhost; Binance, OKX and Coinbase adapters (via ccxt) are lightly tested |
| **Planned** | Backtest/live parity with real exchanges, reconciliation and risk limits; see [ROADMAP.md](ROADMAP.md) |

Stay on Bybit testnet until the in-progress items are closed. `BYBIT_TESTNET` defaults to `true` and controls the API worker, direct fetchers and service defaults; explicit constructor arguments or service `--testnet`/`--mainnet` flags override it. Do not configure API keys that can trade real funds.

**Token:** none. This project has no token, and none is planned.

## How it works

```mermaid
flowchart LR
    subgraph data["Data (dgbit_data)"]
        bybit["Bybit V5 API"] --> adapters["adapters/bybit.py - (binance, okx, coinbase via ccxt)"]
        csv["Local OHLCV CSV"]
        freq["importers/freqtrade.py - Freqtrade candle import"]
        adapters --> cache["cache.py - Parquet cache"]
        freq --> cache
    end

    subgraph core["Trading core (dgbit_core)"]
        strategy["trading/strategy.py - BaseStrategy + registry"]
        backtester["backtesting/backtester.py - metrics + Plotly report"]
        paper["trading/paper.py - PaperTrader (simulated fills)"]
    end

    cache --> backtester
    csv --> backtester
    strategy --> backtester
    strategy --> paper
    adapters -- "confirmed testnet candles" --> paper
    csv -- "replay" --> paper

    subgraph api["API (dgbit_api)"]
        fastapi["main.py + api/routes.py - REST /api/*"]
        worker["workers/backtest_runner.py"]
        ws["WebSocket - /ws/events, /ws/jobs, /ws/paper"]
    end

    fastapi -- "schedule job" --> worker --> backtester
    worker -- "job.* events" --> ws
    paper -- "trade.* events (NNG)" --> ws

    bus["dgbit_services - NNG service bus"]
    exec["dgbit_services/execution.py - order execution (gated, testnet default)"]
    fastapi --> bus --> exec -.-> bybit

    ui["dgbit-ui - Vue 3 dashboard"] --> fastapi
    cli["dgbit CLI - dgbit_cli"] --> backtester
    cli --> paper
    mcp["dgbit-mcp - read-only MCP server"] --> cache

    style exec stroke-dasharray: 5 5
```

Data flows from Bybit (or local CSV files) into a strategy, which is either backtested or run in a paper session. The API schedules backtests on a worker and streams `job.*` and paper `trade.*` events over WebSockets. Real order execution sits behind the service bus, defaults to testnet and is still being ported to the V5 API (dashed).

## Features

| Feature | Status | Link |
|---|---|---|
| Backtester with summary metrics, probabilistic/deflated Sharpe and Plotly reports | ✅ | [Backtesting guide](https://docs.cryptuon.com/dgbit/guides/backtesting/) |
| Built-in strategies: Wavelet Reversal, MA Crossover, RSI, Bollinger Bands | ✅ | [Strategies](#built-in-strategies) |
| Custom strategies on `BaseStrategy` + registry | ✅ | [Custom strategies](https://docs.cryptuon.com/dgbit/guides/strategies/) |
| Bybit V5 market data with Parquet cache; Freqtrade candle import | ✅ | [`dgbit_data`](dgbit-api/src/dgbit_data/) |
| Paper sessions on testnet candles or CSV replay (simulated fills only) | ✅ | [Paper trading](documentation/docs/guides/paper-trading.md) |
| REST API, job WebSocket and paper WebSocket | ✅ | [REST API](https://docs.cryptuon.com/dgbit/api/rest-api/) |
| Claude Code / Codex plugin and read-only `dgbit-mcp` server | ✅ | [Coding agents](documentation/docs/guides/coding-agents.md) |
| Vue 3 dashboard | 🚧 (no UI tests yet) | [`dgbit-ui/`](dgbit-ui/) |
| Live execution service on Bybit V5 | 🚧 | [Live trading](documentation/docs/guides/live-trading.md) |
| Reconciliation and portfolio risk limits | 📋 | [ROADMAP.md](ROADMAP.md) |

## Quick start

Prerequisites: Python 3.11, 3.12 or 3.13 (CI tests all three) and git. Docker is optional.

Install from source. The PyPI package [`dgbit` 0.1.0](https://pypi.org/project/dgbit/) was published in April 2026 and predates the testnet-by-default, CLI and paper-trading changes, so use a checkout until a newer release ships.

```bash
git clone https://github.com/cryptuon/dgbit.git
cd dgbit
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"

# Offline backtest on the bundled sample (no keys, no network)
cd dgbit-api
dgbit backtest run --data tests/data/ma.csv --strategy ma_crossover --output out.json
cd ..

# Offline paper session replaying the same candles (simulated fills only)
dgbit paper run --symbol BTCUSDT --strategy ma_crossover \
  --replay dgbit-api/tests/data/ma.csv --no-events --log reports/replay.jsonl

# Runnable Python examples (offline)
python examples/01_backtest_from_csv.py
```

Use a single-symbol CSV with `timestamp,open,high,low,close,volume` and ISO 8601 timestamps (naive times are treated as UTC). Set `--symbol` to label the trades. Omit `--data` to fetch Bybit testnet candles with `--interval` and `--limit`. The JSON report includes metrics, trades, the equity curve and configuration; an infinite profit factor is written as `null`. See [`examples/`](examples/README.md) for all four scripts.

Start the API on localhost. Set `API_ACCESS_TOKEN` to enable authenticated execution and WebSocket access. See [API access](documentation/docs/api/rest-api.md#api-access).

```bash
dgbit-api --host 127.0.0.1 --port 8000
```

Run what CI runs ([`test.yml`](.github/workflows/test.yml)):

```bash
ruff check .
cd dgbit-api && pytest tests/ -v --tb=short --disable-socket --allow-unix-socket
```

<details>
<summary>Docker</summary>

No prebuilt image is published yet; build locally. Compose binds the API and dashboard to localhost.

```bash
cp dgbit-api/.env.example dgbit-api/.env   # keep BYBIT_TESTNET=true
docker compose up -d
docker compose logs -f api
```

</details>

## Project layout

```
dgbit/
├── dgbit-api/
│   ├── shared/python/dgbit_core/   # trading core: strategies, backtester, paper trader, MCP server
│   ├── src/dgbit_data/             # exchange adapters (Bybit V5 primary), Parquet cache, importers
│   ├── src/dgbit_services/         # NNG service bus: events, jobs, strategy, execution
│   ├── src/dgbit_api/              # FastAPI app, routes, WebSockets, ORM models, backtest worker
│   ├── src/dgbit_cli/              # the `dgbit` CLI (backtest, paper, ...)
│   └── tests/                      # offline pytest suite
├── dgbit-ui/                       # Vue 3 + Vite dashboard
├── examples/                       # runnable offline examples + sample candles
├── research/wavelet_edge/          # wavelet strategy study
├── skills/, commands/, .claude-plugin/   # Claude Code / Codex plugin
├── documentation/                  # MkDocs site (docs.cryptuon.com/dgbit)
└── docs/                           # internal design notes
```

## Contributing

dgbit is small enough to read in an afternoon, and there is real work for every level.

- Start with an issue labelled [`good first issue`](https://github.com/cryptuon/dgbit/issues?q=is%3Aopen+label%3A%22good+first+issue%22), or one labelled [`agent-ready`](https://github.com/cryptuon/dgbit/issues?q=is%3Aopen+label%3Aagent-ready) (scoped with files and "Done when" criteria, for humans and coding agents alike).
- All open work is on the [roadmap board](https://github.com/orgs/cryptuon/projects/1). Questions and ideas go to [Discussions](https://github.com/cryptuon/dgbit/discussions).
- [AGENTS.md](AGENTS.md) has the exact build, lint and test commands and the repo conventions; [CONTRIBUTING.md](CONTRIBUTING.md) has the PR flow.
- Looking for longer-term involvement? See the [Cryptuon talent hub](https://github.com/cryptuon/talent).

Cryptuon Research is community-driven, with no company behind it; mainnet deployments and tokens happen only by community consensus ([charter](https://github.com/cryptuon/.github/blob/main/CHARTER.md)).

## Contributors

Thanks to everyone who has contributed. Pick an issue labelled [`good first issue`](https://github.com/cryptuon/dgbit/issues?q=is%3Aopen+label%3A%22good+first+issue%22)
or browse the [roadmap board](https://github.com/orgs/cryptuon/projects/1) to join them.

[![Contributors](https://contrib.rocks/image?repo=cryptuon/dgbit)](https://github.com/cryptuon/dgbit/graphs/contributors)

See the [org-wide contributors wall](https://github.com/cryptuon/.github/blob/main/CONTRIBUTORS.md).

## Research

The [wavelet study](research/wavelet_edge/README.md) compares wavelet entries with seeded random controls on Bybit spot data. It evaluated the predictor before [#73](https://github.com/cryptuon/dgbit/pull/73) fixed the [inactive default signal](https://github.com/cryptuon/dgbit/issues/71); it did not evaluate the revised default.

An [offline replay](dgbit-api/tests/test_execution_parity.py) compares entry and exit fills and fees for a fixed breakout strategy in the backtester and the simulated adapter. Parity with live exchanges remains a [roadmap goal](ROADMAP.md). See the [replay assumptions](documentation/docs/guides/backtesting.md#simulated-execution-replay).

## Reference

### Built-in strategies

| Strategy | Type | Description |
|----------|------|-------------|
| **Wavelet Reversal** | Mean Reversion | Daubechies wavelet decomposition for trend reversal detection |
| **MA Crossover** | Trend Following | Classic moving average crossover signals |
| **RSI** | Momentum | Relative Strength Index overbought/oversold signals |
| **Bollinger Bands** | Volatility | Breakout detection using Bollinger Band boundaries |

### Python API

```python
from dgbit_core.backtesting.backtester import Backtester, BacktestConfig
from dgbit_core.trading.strategy import WaveletReversalStrategy
from dgbit_core.data.data_fetcher import BybitDataFetcher

# Fetch historical data (public endpoint, no API key needed)
fetcher = BybitDataFetcher(testnet=False)  # Public mainnet prices, no keys
data = fetcher.get_kline_data("BTCUSDT", interval="15", limit=1000)

config = BacktestConfig(initial_capital=10000.0, transaction_fee=0.001)

backtester = Backtester(config=config)
backtester.strategy = WaveletReversalStrategy(min_signal_threshold=0.75)
result = backtester.run(data)

print(f"Total Return: {result.metrics['total_return']:.2%}")
print(f"Win Rate: {result.metrics['win_rate']:.2%}")
print(f"Max Drawdown: {result.metrics['max_drawdown']:.2%}")
```

Exchange adapters return timezone-aware UTC timestamps. Use aware datetimes when comparing candles. `CacheManager.get` treats naive range bounds as UTC and converts aware bounds to UTC. Both endpoints are inclusive. If you have older Parquet files with naive local timestamps, rebuild those caches before appending UTC candles: the original time zone cannot be inferred from the stored wall times.

### Creating custom strategies

```python
from dgbit_core.trading.strategy import (
    BaseStrategy,
    StrategyMetadata,
    SignalType,
    strategy_registry
)

class MyMomentumStrategy(BaseStrategy):
    """Custom momentum-based trading strategy."""

    metadata = StrategyMetadata(
        name="my_momentum",
        description="Custom momentum strategy with volume confirmation",
        author="Your Name",
        version="1.0.0",
        signal_type=SignalType.MOMENTUM,
        parameters={
            "lookback_period": {"type": "int", "default": 14},
            "volume_threshold": {"type": "float", "default": 1.5},
        },
    )

    def __init__(self, lookback_period: int = 14, volume_threshold: float = 1.5, **kwargs):
        super().__init__(**kwargs)
        self.lookback_period = lookback_period
        self.volume_threshold = volume_threshold

    def generate_signal(self, data):
        momentum = data['close'].pct_change(self.lookback_period).iloc[-1]
        volume_ratio = data['volume'].iloc[-1] / data['volume'].mean()

        if momentum > 0.02 and volume_ratio > self.volume_threshold:
            return 0.8  # Strong buy signal
        elif momentum < -0.02 and volume_ratio > self.volume_threshold:
            return 0.2  # Strong sell signal
        return 0.5  # Neutral

strategy_registry.register(MyMomentumStrategy)
```

### REST endpoints

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/api/health` | GET | Service health and stats |
| `/api/backtests` | POST | Schedule a backtest job |
| `/api/jobs` | GET | List all jobs |
| `/api/jobs/{uuid}` | GET | Get job status and results |
| `/api/data/klines` | GET | Fetch OHLCV data |
| `/api/data/symbols` | GET | List available trading pairs |
| `/api/strategies` | GET | List available strategies |
| `/api/strategies/{name}/signal` | POST | Generate trading signal |
| `/api/execution/orders` | POST | Place an order |
| `/api/execution/positions` | GET | Get open positions |

### WebSocket events

Set `API_ACCESS_TOKEN` in the API process and enter it in the dashboard's API
access form to connect. If using a browser client directly, send the token as
the first message and wait for `authenticated` before submitting a backtest.

```javascript
function monitorJobs(token) {
  const ws = new WebSocket('ws://localhost:8000/api/ws/events');
  ws.onopen = () => ws.send(JSON.stringify({ type: 'authenticate', token }));
  ws.onmessage = ({ data }) => {
    const { type, payload } = JSON.parse(data);
    if (type.startsWith('job.')) console.log(type, payload.job_id, payload.status);
  };
  return ws;
}
```

The stream emits `job.created`, `job.started`, `job.completed`, `job.failed` and `job.cancelled`. To follow one job, connect to `/api/ws/jobs/{job_uuid}`. Use `GET /api/jobs/{job_uuid}` for results, error details or the latest state after reconnecting. Simulated paper fills are relayed read-only on `/api/ws/paper`. See the [WebSocket reference](documentation/docs/api/websocket.md) for the message format and delivery limits.

### Coding agents

This repository is also a Claude Code and Codex plugin with skills for writing strategies, backtesting them and reviewing the results: `claude plugin marketplace add cryptuon/dgbit` then `claude plugin install dgbit@dgbit`. The skills are backtest-only: they never place orders or handle API keys. See [Coding agents](documentation/docs/guides/coding-agents.md) and [`llms.txt`](llms.txt). [Use dgbit and Bybit MCP together](documentation/docs/guides/agents-with-bybit-mcp.md) for cached backtests and live market queries in the same client.

<!-- mcp-name: io.github.cryptuon/dgbit -->

### Read-only MCP server

Install the MCP extra with `python -m pip install 'dgbit[mcp]'`. Connect Claude Code with the following command.

```sh
claude mcp add --transport stdio dgbit -- dgbit-mcp --cache-dir /absolute/path/to/cache
```

For clients that use `mcpServers`, substitute the executable and cache directory paths.

```json
{
  "mcpServers": {
    "dgbit": {
      "command": "/absolute/path/to/dgbit-mcp",
      "args": ["--cache-dir", "/absolute/path/to/cache"]
    }
  }
}
```

The alpha server reads local data and runs cached backtests without exchange
credentials. See the [MCP guide](https://docs.cryptuon.com/dgbit/guides/mcp/).

### Configuration

Create a `.env` file with your settings:

```env
# Bybit API (only needed for order execution; keep it on testnet)
BYBIT_API_KEY=your_api_key
BYBIT_API_SECRET=your_api_secret
BYBIT_TESTNET=true   # safe default; false selects mainnet

# Application settings
ENVIRONMENT=development
LOG_LEVEL=INFO

# Default trading parameters
DEFAULT_SYMBOL=BTCUSDT
DEFAULT_INTERVAL=1

# Service bus addresses
NNG_COMMAND_ADDRESS=ipc:///tmp/dgbit_cmd.ipc
NNG_EVENT_ADDRESS=ipc:///tmp/dgbit_events.ipc
```

### Documentation

Full documentation is at **[docs.cryptuon.com/dgbit](https://docs.cryptuon.com/dgbit/)**:

- [Installation guide](https://docs.cryptuon.com/dgbit/getting-started/installation/)
- [Quick start tutorial](https://docs.cryptuon.com/dgbit/getting-started/quickstart/)
- [Strategy development](https://docs.cryptuon.com/dgbit/guides/strategies/)
- [Backtesting guide](https://docs.cryptuon.com/dgbit/guides/backtesting/)
- [Troubleshooting](documentation/docs/guides/troubleshooting.md)
- [API reference](https://docs.cryptuon.com/dgbit/api/rest-api/)
- [Docker deployment](https://docs.cryptuon.com/dgbit/deployment/docker/)

## Disclaimer

**Trading cryptocurrencies involves significant risk.** This software is provided for educational and research purposes only. Past performance does not guarantee future results. Always test strategies thoroughly with paper trading before using real funds. The authors are not responsible for any financial losses incurred while using this software.

---

## Part of Cryptuon Research

`dgbit` is one of [20 open-source blockchain-infrastructure projects](https://www.cryptuon.com/projects) from **[Cryptuon Research](https://www.cryptuon.com)** — blockchain theory, shipped as protocols.

**Related projects:** [PolyBot](https://polybot.cryptuon.com/) · [Moby Market](https://mobymarket.cryptuon.com/) · [Mentat](https://mentat.cryptuon.com/)

Docs: [docs.cryptuon.com/dgbit](https://docs.cryptuon.com/dgbit/) · Contact: [contact@cryptuon.com](mailto:contact@cryptuon.com)

Part of [Cryptuon Research](https://www.cryptuon.com). MIT licensed. See [LICENSE](LICENSE).

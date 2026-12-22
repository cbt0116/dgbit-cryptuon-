<p align="center">
  <h1 align="center">dgbit</h1>
  <p align="center">
    <strong>Backtest-to-Live Algorithmic Trading Framework for Bybit</strong>
  </p>
  <p align="center">
    Build, backtest, and execute crypto strategies — human-run, scheduled, or agent-operated
  </p>
</p>

<p align="center">
  <a href="https://pypi.org/project/dgbit/"><img src="https://img.shields.io/pypi/v/dgbit?color=blue&label=PyPI" alt="PyPI version"></a>
  <a href="https://pypi.org/project/dgbit/"><img src="https://img.shields.io/pypi/pyversions/dgbit" alt="Python versions"></a>
  <a href="https://github.com/cryptuon/dgbit/actions"><img src="https://img.shields.io/github/actions/workflow/status/cryptuon/dgbit/test.yml?label=Tests" alt="Tests"></a>
  <a href="https://docs.cryptuon.com/dgbit"><img src="https://img.shields.io/badge/docs-mkdocs-blue" alt="Documentation"></a>
  <a href="https://github.com/cryptuon/dgbit/blob/main/LICENSE"><img src="https://img.shields.io/github/license/cryptuon/dgbit" alt="License"></a>
</p>

<p align="center">
  <a href="https://docs.cryptuon.com/dgbit">Documentation</a> |
  <a href="https://docs.cryptuon.com/dgbit/getting-started/quickstart/">Quick Start</a> |
  <a href="https://docs.cryptuon.com/dgbit/guides/strategies/">Strategy Guide</a> |
  <a href="https://github.com/cryptuon/dgbit/issues">Issues</a>
</p>

**[🌐 Site](https://dgbit.cryptuon.com/) · [📚 Docs](https://docs.cryptuon.com/dgbit/) · [📦 PyPI package](https://pypi.org/project/dgbit/) · [🔬 Cryptuon Research](https://github.com/cryptuon)**

---

## What dgbit is

**dgbit** is a Python framework to backtest crypto trading strategies on Bybit data and run them via a REST and WebSocket API. It is a Python package and a small multi-service stack (FastAPI, an NNG service bus, and a Vue 3 dashboard) that lets you research a strategy against historical data, run it in simulation, and work towards executing it live through the same interface.

Use it to:

- **Backtest strategies** on historical Bybit OHLCV before risking real capital
- **Place orders** on Bybit (testnet first) through a V5 adapter; the end-to-end live execution service is still being ported to the V5 API (see [Project status](#project-status))
- **Build custom strategies** on a pluggable base class — no config DSL to learn
- **Monitor and drive** the system over a REST API, a WebSocket event stream, and a Vue 3 dashboard
- **Deploy anywhere** with `pip install` or `docker-compose`

Whether you're a quantitative trader developing new strategies, a developer building trading automation, or a team wiring an autonomous agent to a venue, dgbit gives you the building blocks: backtester, strategy interface, exchange adapters, and event bus.

### Why this matters in 2026

Trading infrastructure is moving from hand-run scripts toward systems that are **operated programmatically — increasingly by agents**. dgbit provides a strategy interface, a REST surface for scheduling backtests and placing orders, and a real-time event stream (`job.*`, `trade.*`, `signal.generated`).

An [offline replay](dgbit-api/tests/test_execution_parity.py) compares entry and exit fills and fees for a fixed breakout strategy in the backtester and simulated adapter. Parity with live exchanges remains a [roadmap goal](ROADMAP.md). See the [replay assumptions](documentation/docs/guides/backtesting.md#simulated-execution-replay).

dgbit is not an "AI trading bot" and makes no return claims. It is the honest layer underneath one: a framework whose API, WebSocket events, and plugin strategy model make it straightforward to put a human, a cron job, or an agent in the driver's seat — with Bybit as the primary venue. See [ROADMAP.md](ROADMAP.md) for where this is going and the cheapest path to running it in production.

## Key Features

| Feature | Description |
|---------|-------------|
| **Multi-Strategy Support** | Wavelet reversal, MA crossover, RSI, Bollinger Bands, and custom strategies |
| **Backtesting** | In-memory simulation with summary metrics and interactive Plotly reports |
| **Live execution** *(in progress)* | Bybit V5 adapter for orders, balances and positions; the execution service, reconciliation and risk limits are still being built |
| **Service bus** | NNG-based IPC messaging between the API, workers and services |
| **REST API** | FastAPI backend with WebSocket event stream (no authentication yet; run it on localhost only) |
| **Web Dashboard** | Vue 3 frontend for monitoring and control |
| **Docker** | Dockerfiles and docker-compose for local deployment |

## Quick Start

### Installation

```bash
# Install from PyPI
pip install dgbit

# Or build the images locally (no prebuilt image is published yet)
docker compose build
```

### Run Your First Backtest

For an offline Python walkthrough, start with the [runnable examples](examples/README.md).
The first script reads the bundled BTCUSDT candles and writes interactive charts to `reports/`.

From a source checkout with dgbit installed, run the sample offline:

```bash
cd dgbit-api
dgbit backtest run --data tests/data/ma.csv --strategy ma_crossover --output out.json
```

Use a single-symbol CSV with `timestamp,open,high,low,close,volume` and ISO 8601
timestamps (naive times are treated as UTC). Set `--symbol` to label the trades.
Omit `--data` to fetch Bybit testnet candles with `--interval` and `--limit`.
The JSON report includes metrics, trades, the equity curve and configuration.
An infinite profit factor is written as `null`.

Or use the Python API:

```python
from dgbit_core.backtesting.backtester import Backtester, BacktestConfig
from dgbit_core.trading.strategy import WaveletReversalStrategy
from dgbit_core.data.data_fetcher import BybitDataFetcher

# Fetch historical data (public endpoint, no API key needed)
fetcher = BybitDataFetcher(testnet=False)  # Public mainnet prices, no keys
data = fetcher.get_kline_data("BTCUSDT", interval="15", limit=1000)

# Configure and run backtest
config = BacktestConfig(
    initial_capital=10000.0,
    transaction_fee=0.001,
)

backtester = Backtester(config=config)
backtester.strategy = WaveletReversalStrategy(min_signal_threshold=0.75)
result = backtester.run(data)

# View results
print(f"Total Return: {result.metrics['total_return']:.2%}")
print(f"Win Rate: {result.metrics['win_rate']:.2%}")
print(f"Max Drawdown: {result.metrics['max_drawdown']:.2%}")
```

Exchange adapters return timezone-aware UTC timestamps. Use aware datetimes when
comparing candles. `CacheManager.get` treats naive range bounds as UTC and converts
aware bounds to UTC. Both endpoints are inclusive.

If you have older Parquet files with naive local timestamps, rebuild those caches
before appending UTC candles: the original time zone cannot be inferred from the
stored wall times.

### Start the API Server

```bash
dgbit-api --host 127.0.0.1 --port 8000
```

### Docker Deployment

```bash
# Clone the repository
git clone https://github.com/cryptuon/dgbit.git
cd dgbit

# Configure environment
cp dgbit-api/.env.example dgbit-api/.env
# Edit .env with your Bybit API credentials

# Start all services
docker compose up -d

# View logs
docker compose logs -f api
```

## Architecture

```
                           dgbit Platform
    ┌─────────────────────────────────────────────────────────────┐
    │                                                              │
    │   ┌──────────────────────────────────────────────────────┐  │
    │   │                   Vue 3 Dashboard                     │  │
    │   │    Charts | Portfolio | Strategies | Monitoring       │  │
    │   └──────────────────────────────────────────────────────┘  │
    │                           │ HTTP / WebSocket                 │
    │                           ▼                                  │
    │   ┌──────────────────────────────────────────────────────┐  │
    │   │                 FastAPI REST API                      │  │
    │   │   /backtests  /jobs  /data  /strategies  /execution   │  │
    │   └──────────────────────────────────────────────────────┘  │
    │            │                │                │               │
    │            │ NNG IPC        │ NNG IPC        │ NNG IPC       │
    │            ▼                ▼                ▼               │
    │   ┌──────────────┐ ┌──────────────┐ ┌──────────────────┐   │
    │   │ Data Service │ │   Backtest   │ │ Strategy Service │   │
    │   │ (Market Data)│ │    Worker    │ │ (Signal Gen)     │   │
    │   └──────────────┘ └──────────────┘ └──────────────────┘   │
    │                                                              │
    │   ┌──────────────────────────────────────────────────────┐  │
    │   │               Shared Trading Core                     │  │
    │   │  Strategies | Backtesting | Position Tracking | Data  │  │
    │   └──────────────────────────────────────────────────────┘  │
    │                           │                                  │
    └───────────────────────────┼──────────────────────────────────┘
                                ▼
                         Bybit Exchange API
```

## Built-in Trading Strategies

| Strategy | Type | Description |
|----------|------|-------------|
| **Wavelet Reversal** | Mean Reversion | Daubechies wavelet decomposition for trend reversal detection |
| **MA Crossover** | Trend Following | Classic moving average crossover signals |
| **RSI** | Momentum | Relative Strength Index overbought/oversold signals |
| **Bollinger Bands** | Volatility | Breakout detection using Bollinger Band boundaries |

The [wavelet study](research/wavelet_edge/README.md) evaluated the predictor
before [#73](https://github.com/cryptuon/dgbit/pull/73) fixed the
[inactive default signal](https://github.com/cryptuon/dgbit/issues/71).
The study did not evaluate the revised default.

### Creating Custom Strategies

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
        # Your strategy logic here
        momentum = data['close'].pct_change(self.lookback_period).iloc[-1]
        volume_ratio = data['volume'].iloc[-1] / data['volume'].mean()
        
        if momentum > 0.02 and volume_ratio > self.volume_threshold:
            return 0.8  # Strong buy signal
        elif momentum < -0.02 and volume_ratio > self.volume_threshold:
            return 0.2  # Strong sell signal
        return 0.5  # Neutral

# Register your strategy
strategy_registry.register(MyMomentumStrategy)
```

## API Reference

### REST Endpoints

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

### WebSocket Events

Connect before submitting a backtest to follow its status.

```javascript
const ws = new WebSocket('ws://localhost:8000/api/ws/events');
ws.onmessage = ({ data }) => {
  const { type, payload } = JSON.parse(data);
  if (type.startsWith('job.')) console.log(type, payload.job_id, payload.status);
};
```

The stream emits `job.created`, `job.started`, `job.completed`, `job.failed` and
`job.cancelled`. To follow one job, connect to `/api/ws/jobs/{job_uuid}`.
Use `GET /api/jobs/{job_uuid}` for results, error details or the latest state
after reconnecting. See the [WebSocket reference](documentation/docs/api/websocket.md)
for the message format and delivery limits.

**Coding agents.** This repository is also a Claude Code and Codex plugin with skills for writing strategies, backtesting them and reviewing the results: `claude plugin marketplace add cryptuon/dgbit` then `claude plugin install dgbit@dgbit`. The skills are backtest-only: they never place orders or handle API keys. See [Coding Agents](https://docs.cryptuon.com/dgbit/guides/coding-agents/) and [`llms.txt`](llms.txt).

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

[Use dgbit and Bybit MCP together](https://docs.cryptuon.com/dgbit/guides/agents-with-bybit-mcp/) for cached backtests and live market queries in the same client.

## Project status

dgbit is alpha research software.

What works today, verified by the test suite (`pytest dgbit-api/tests`, offline):

- Backtester, built-in strategies and the strategy registry
- Bybit V5 market data (klines, tickers, instruments) through pybit 5.x
- Bybit V5 order/balance/position calls in `dgbit_data.adapters.bybit` (tested against mocked pybit, not against a live account)
- FastAPI job API and the NNG service bus primitives

In progress or not yet safe for real funds:

- `dgbit_services/execution.py` still uses the pre-V5 pybit API and needs porting to the V5 adapter
- The execution service supports [per-order quantity and notional limits](documentation/docs/api/rest-api.md#order-limits). Both are disabled by default and do not track portfolio exposure.
- The REST API has no authentication, and CORS allows any origin
- Binance, OKX and Coinbase adapters (via ccxt) exist but are lightly tested; Bybit is the primary venue

Stay on Bybit testnet until these are closed. `BYBIT_TESTNET` now defaults to `true` and controls the API worker, direct fetchers and service defaults; explicit constructor arguments or service `--testnet`/`--mainnet` flags override it. Do not configure API keys that can trade real funds. See the [issues](https://github.com/cryptuon/dgbit/issues) and [ROADMAP.md](ROADMAP.md).

**Token:** none. This project has no token, and none is planned.

## Configuration

Create a `.env` file with your settings:

```env
# Bybit API (required for live trading)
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

## Documentation

Comprehensive documentation is available at **[docs.cryptuon.com/dgbit](https://docs.cryptuon.com/dgbit)**:

- [Installation Guide](https://docs.cryptuon.com/dgbit/getting-started/installation/)
- [Quick Start Tutorial](https://docs.cryptuon.com/dgbit/getting-started/quickstart/)
- [Strategy Development](https://docs.cryptuon.com/dgbit/guides/strategies/)
- [Backtesting Guide](https://docs.cryptuon.com/dgbit/guides/backtesting/)
- [Troubleshooting](documentation/docs/guides/troubleshooting.md)
- [API Reference](https://docs.cryptuon.com/dgbit/api/rest-api/)
- [Docker Deployment](https://docs.cryptuon.com/dgbit/deployment/docker/)

## Development

```bash
# Clone repository
git clone https://github.com/cryptuon/dgbit.git
cd dgbit

# Install development dependencies
pip install -e ".[dev]"

# Run tests
pytest dgbit-api/tests/

# Run linting
ruff check .

# Start development server
cd dgbit-api
uvicorn dgbit_api.main:app --reload
```

## Contributing

Contributions are welcome. Start with [CONTRIBUTING.md](CONTRIBUTING.md) and [AGENTS.md](AGENTS.md) (exact build, lint and test commands). Open work is on the [roadmap board](https://github.com/orgs/cryptuon/projects/1); issues labelled [`good first issue`](https://github.com/cryptuon/dgbit/labels/good%20first%20issue) and [`agent-ready`](https://github.com/cryptuon/dgbit/labels/agent-ready) are scoped for newcomers and coding agents. Questions go to [Discussions](https://github.com/cryptuon/dgbit/discussions).

## Contributors

Thanks to everyone who has contributed. Pick an issue labelled [`good first issue`](https://github.com/cryptuon/dgbit/issues?q=is%3Aopen+label%3A%22good+first+issue%22)
or browse the [roadmap board](https://github.com/orgs/cryptuon/projects/1) to join them.

[![Contributors](https://contrib.rocks/image?repo=cryptuon/dgbit)](https://github.com/cryptuon/dgbit/graphs/contributors)

See the [org-wide contributors wall](https://github.com/cryptuon/.github/blob/main/CONTRIBUTORS.md).

## License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

## Disclaimer

**Trading cryptocurrencies involves significant risk.** This software is provided for educational and research purposes only. Past performance does not guarantee future results. Always test strategies thoroughly with paper trading before using real funds. The authors are not responsible for any financial losses incurred while using this software.

---

## Part of Cryptuon Research

`dgbit` is one of [20 open-source blockchain-infrastructure projects](https://www.cryptuon.com/projects) from **[Cryptuon Research](https://www.cryptuon.com)** — blockchain theory, shipped as protocols.

**Related projects:** [PolyBot](https://polybot.cryptuon.com/) · [Moby Market](https://mobymarket.cryptuon.com/) · [Mentat](https://mentat.cryptuon.com/)

Docs: [docs.cryptuon.com/dgbit](https://docs.cryptuon.com/dgbit/) · Contact: [contact@cryptuon.com](mailto:contact@cryptuon.com)

---

<p align="center">
  Made with care by <a href="https://github.com/cryptuon">Cryptuon</a>
</p>

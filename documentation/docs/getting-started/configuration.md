# Configuration

This guide covers configuration options for dgbit.

## Environment Variables

dgbit's API uses `pydantic-settings` to load values from a `.env` file or the process environment. The schema is `dgbit_api.core.config.Settings`.

```bash
cp dgbit-api/.env.example dgbit-api/.env
```

### Settings consumed by the API

| Variable | Setting | Default |
|----------|---------|---------|
| `APP_NAME` | `app_name` | `dgbit-api` |
| `API_PREFIX` | `api_prefix` | `/api` |
| `ENVIRONMENT` | `environment` | `development` |
| `LOG_LEVEL` | `log_level` | `INFO` |
| `NNG_COMMAND_ADDRESS` | `nng_command_address` | `ipc:///tmp/dgbit_commands.ipc` |
| `NNG_EVENT_ADDRESS` | `nng_event_address` | `ipc:///tmp/dgbit_events.ipc` |
| `DEFAULT_SYMBOL` | `default_symbol` | `BTCUSDT` |
| `DEFAULT_INTERVAL` | `default_interval` | `1` |
| `BYBIT_API_KEY` | `bybit_api_key` | `""` |
| `BYBIT_API_SECRET` | `bybit_api_secret` | `""` |
| `BYBIT_TESTNET` | `bybit_testnet` | `true` |

!!! note "Match the API and worker addresses"
    Use the same command and event addresses in both processes. The default
    command socket is `dgbit_commands.ipc` and Compose uses `dgbit_cmd.ipc`.
    Both use `dgbit_events.ipc` for worker job updates. Reserve a separate
    address for the general service bus.

### Variables read elsewhere

- The database URL is **not** environment-configurable. `dgbit_api.db.connection` hardcodes `sqlite://db/dgbit.db`.

## Example .env File

```env
# Environment
ENVIRONMENT=development
LOG_LEVEL=INFO

# Bybit API (get from https://www.bybit.com/app/user/api-management)
BYBIT_API_KEY=your_api_key_here
BYBIT_API_SECRET=your_api_secret_here
BYBIT_TESTNET=true

# Trading defaults
DEFAULT_SYMBOL=BTCUSDT
DEFAULT_INTERVAL=15

# Service bus
NNG_COMMAND_ADDRESS=ipc:///tmp/dgbit_cmd.ipc
NNG_EVENT_ADDRESS=ipc:///tmp/dgbit_events.ipc
```

## Getting Bybit API Keys

1. Log in to [Bybit](https://www.bybit.com/)
2. Go to **Account** > **API Management**
3. Click **Create New Key**
4. Enable permissions:
    - **Read** - Required for data fetching
    - **Trade** - Required for order execution (optional)
5. Copy the API key and secret
6. Add to your `.env` file

!!! warning "API Key Security"
    - Never commit API keys to version control
    - Use testnet keys for development
    - Restrict API key permissions to what's needed
    - Set IP restrictions when possible

## Testnet vs Mainnet

For development and testing, use Bybit's testnet:

```env
BYBIT_TESTNET=true
```

Get testnet API keys from [testnet.bybit.com](https://testnet.bybit.com/).

`BYBIT_TESTNET` is read from the process environment or `.env` and defaults to
`true` when unset. The API worker, direct fetchers, and service defaults use this
setting. HTTP and WebSocket connections on a fetcher use the same environment.
Invalid boolean values fail configuration validation.

An explicit `testnet=True` or `testnet=False` argument (or an explicit
`ExchangeConfig`) overrides the setting. The data and execution service commands
accept mutually exclusive `--testnet` and `--mainnet` flags, which also override
the setting. Without a flag, they use `BYBIT_TESTNET`. The existing `dgbit` CLI
commands explicitly select testnet. Startup logs identify the selected Bybit
environment; they do not log credentials.

For research on public mainnet prices, select mainnet explicitly without keys:

```python
from dgbit_core.data.data_fetcher import BybitDataFetcher

fetcher = BybitDataFetcher(testnet=False)
```

### Bybit execution

The execution service defaults to `simulated`. Selecting `--exchange bybit`
delegates to the shared V5 adapter inside the execution process. The
environment flag selects the venue. It does not supply credentials. Keep
the API on localhost and stay on testnet. Only mocked calls have been tested.

- `--category spot` is the default. Spot market quantities are in base units.
  Use balances for holdings. The service rejects spot position closes.
- `--category linear` enables derivative positions. Queries without a symbol
  use USDT settlement. Closing orders carry the position index when available
  and use [reduce-only](https://bybit-exchange.github.io/docs/v5/order/create-order).
- The service accepts market and limit orders. A submission can be open
  with zero filled. A [cancellation acknowledgement](https://bybit-exchange.github.io/docs/v5/order/cancel-order)
  is asynchronous. Use `get_order` to refresh the status and filled quantity.
  The NNG client can supply the symbol for orders outside the local cache.
  `get_orders` lists cached snapshots only.

If a submission fails or an order lookup is unavailable, check the exchange
before retrying. A transport error can leave the outcome unknown.

## Backtest Configuration

Configure backtests programmatically:

```python
from dgbit_core.backtesting import BacktestConfig

config = BacktestConfig(
    initial_capital=10000.0,    # Starting capital
    transaction_fee=0.001,      # 0.1% per trade
    train_split=0.7,            # 70% train, 30% test
    report_dir="reports",       # Where to save reports
)
```

## Strategy Configuration

Each strategy has its own parameters. The `WaveletReversalStrategy` constructor accepts the common base options only:

```python
from dgbit_core.trading.strategy import WaveletReversalStrategy

strategy = WaveletReversalStrategy(
    min_signal_threshold=0.75,  # Minimum signal to enter
    take_profit_pct=0.002,      # Take profit, default 0.002
    stop_loss_pct=0.005,        # Stop loss, default 0.005
)
```

See [Built-in Strategies](../reference/strategies-ref.md) for parameters per strategy.

## Docker Configuration

When running with Docker, pass environment variables:

```bash
docker run -e BYBIT_API_KEY=xxx -e BYBIT_API_SECRET=xxx cryptuon/dgbit
```

Or use docker-compose with an env file:

```yaml
# docker-compose.yml
services:
  api:
    env_file:
      - .env
```

## Logging Configuration

dgbit uses loguru for structured logging. Configure via environment:

```env
LOG_LEVEL=DEBUG  # See all logs
LOG_LEVEL=INFO   # Standard logging
LOG_LEVEL=ERROR  # Errors only
```

## Database Configuration

dgbit uses SQLite via Tortoise ORM for job tracking. The connection string is hardcoded in `dgbit_api/db/connection.py`:

```python
DATABASE_URL = "sqlite://db/dgbit.db"
```

The database file is created automatically on first run; the schema is generated by `Tortoise.generate_schemas()`. There is no environment variable to override this in the current release.

## Next Steps

- [Trading Strategies](../guides/strategies.md) - Configure and use strategies
- [Docker Deployment](../deployment/docker.md) - Production configuration
- [Configuration Reference](../reference/configuration.md) - Complete reference

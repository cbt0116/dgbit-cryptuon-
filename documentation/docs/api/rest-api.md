# REST API Reference

Complete reference for dgbit's REST API endpoints.

## Base URL

```
http://localhost:8000/api
```

## API access

Set a random operator token in `API_ACCESS_TOKEN` before starting the API.
Compose passes this variable to the API container and binds the exposed port
to `127.0.0.1` by default. The token is separate from Bybit credentials.

All `/api/execution/*` requests require an `Authorization: Bearer <token>`
header. A missing or incorrect token returns HTTP 401. If the server token
is unset, execution and WebSocket access are disabled. Market data, health,
backtest and job REST routes remain available locally.

```sh
curl -H "Authorization: Bearer $API_ACCESS_TOKEN" http://127.0.0.1:8000/api/execution/balance
```

The dashboard accepts the token in its API access form and keeps it in memory
until cleared or the tab reloads. Browser origins default to
`http://localhost:3000` and `http://127.0.0.1:3000`. To override them, set
`API_CORS_ORIGINS` to a JSON array of exact origins, for example
`["https://dashboard.example.org"]`. Configure HTTPS for remote deployments
and protect the other REST routes at your network or proxy boundary.
See the [WebSocket authentication flow](websocket.md#authentication).

## Endpoints

### System

#### Health Check

Check service health and get statistics.

```http
GET /api/health
```

**Response:**

```json
{
    "service": "dgbit-api",
    "environment": "development",
    "status": "ok",
    "version": "0.2.0",
    "stats": { /* output of JobService.get_stats() */ }
}
```

`service` is the value of `Settings.app_name` (`dgbit-api` by default) and `environment` reflects `Settings.environment`.

---

### Backtests

#### Schedule Backtest

Run a backtest on public Bybit spot candles. The worker needs no API keys and uses
the configured Bybit environment (testnet by default). Each job gets a fresh
strategy and backtester.

```http
POST /api/backtests
Content-Type: application/json
```

**Request Body:**

```json
{
    "symbol": "BTCUSDT",
    "interval": "15",
    "limit": 1000,
    "initial_capital": 10000.0,
    "transaction_fee": 0.001,
    "strategy": "rsi",
    "strategy_params": {"period": 14, "oversold": 30}
}
```

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `symbol` | string | No | Trading pair (default: BTCUSDT) |
| `interval` | string | No | Bybit interval code such as `"60"` or dashboard label such as `"1h"`. Defaults to `"1"`. |
| `limit` | integer | No | Positive candle count. Defaults to 1000 and is capped at 1000 per request. |
| `initial_capital` | number | No | Positive starting capital. Defaults to 10000.0. |
| `transaction_fee` | number | No | Nonnegative fee fraction per side. Defaults to 0.001. |
| `strategy` | string | No | Registered strategy name. Defaults to `wavelet_reversal`. |
| `strategy_params` | object | No | Keyword arguments for the strategy constructor. Defaults to `{}`. |

The built-ins are `wavelet_reversal`, `ma_crossover`, `rsi`, and `bollinger_bands`.
An unknown strategy returns HTTP 422 before the API creates a job. Register any
custom strategy in both the API and worker processes.

**Response (worker dispatch succeeded):**

```json
{
    "job_id": "550e8400-e29b-41d4-a716-446655440000",
    "status": "completed",
    "message": "Backtest job completed"
}
```

The API waits for the worker's reply. A worker error returns `status` set to
`failed` and an `error`. If dispatch fails, the API returns HTTP 200 with the
job ID and a `warning`. Use `GET /api/jobs/{job_id}` to inspect the saved job.
Completed results include the request settings, `metrics` and `trades`. An
infinite profit factor is represented as JSON `null`.

---

### Jobs

#### List Jobs

Get all jobs with optional filtering.

```http
GET /api/jobs
GET /api/jobs?status=completed
GET /api/jobs?job_type=backtest
GET /api/jobs?limit=20
```

**Query Parameters:**

| Parameter | Type | Description |
|-----------|------|-------------|
| `status` | `JobStatus` | Filter by status (`pending`, `running`, `completed`, `failed`, `cancelled`) |
| `job_type` | `JobType` | Filter by type (see `dgbit_api.db.models.JobType`) |
| `limit` | int | Max rows (1-100, default 50) |

**Response:** a JSON array of job objects (the endpoint does not wrap them in a `{jobs, total}` envelope):

```json
[
    {
        "id": 1,
        "uuid": "550e8400-e29b-41d4-a716-446655440000",
        "job_type": "backtest",
        "status": "completed",
        "payload": {"symbol": "BTCUSDT", "limit": 1000},
        "result": {"total_trades": 15, "win_rate": 0.6},
        "error": null,
        "created_at": "2024-01-15T10:30:00",
        "updated_at": "2024-01-15T10:30:45",
        "started_at": "2024-01-15T10:30:01",
        "completed_at": "2024-01-15T10:30:45"
    }
]
```

There is also a `GET /api/jobs/stats` endpoint that returns the same `stats` block as `/api/health`.

#### Get Job

Get a specific job by UUID.

```http
GET /api/jobs/{uuid}
```

**Response:**

```json
{
    "id": 1,
    "uuid": "550e8400-e29b-41d4-a716-446655440000",
    "job_type": "backtest",
    "status": "completed",
    "payload": {
        "symbol": "BTCUSDT",
        "interval": "15",
        "limit": 1000
    },
    "result": {
        "total_trades": 15,
        "win_rate": 0.60,
        "total_return": 0.12,
        "max_drawdown": 0.05
    },
    "error": null,
    "created_at": "2024-01-15T10:30:00Z",
    "updated_at": "2024-01-15T10:30:45Z",
    "started_at": "2024-01-15T10:30:01Z",
    "completed_at": "2024-01-15T10:30:45Z"
}
```

#### Cancel Job

Cancel a pending or running job. Returns `400` if the job is not in `pending` or `running` status.

```http
POST /api/jobs/{job_uuid}/cancel
```

**Response:**

```json
{
    "job_id": "550e8400-e29b-41d4-a716-446655440000",
    "status": "cancelled"
}
```

Note: the route only marks the job row as cancelled in the database; it does not signal the worker.

---

### Data

#### Get Klines

Fetch OHLCV candlestick data via the data service.

```http
GET /api/data/klines?symbol=BTCUSDT&interval=1h&limit=100
```

**Query Parameters:**

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `symbol` | string | No | Trading pair (default `BTCUSDT`) |
| `interval` | string | No | Candle interval or native code (default `1h`) |
| `limit` | integer | No | Number of candles (1-1000, default 100) |
| `use_cache` | bool | No | Use cached data when available (default `true`) |

The API accepts `1m`, `5m`, `15m`, `30m`, `1h`, `4h`, `1d`, `1w`, and `1M`.
The corresponding native codes are `1`, `5`, `15`, `30`, `60`, `240`, `D`, `W`, and `M`.
Case matters. Use `1m` for a minute and `1M` for a month. Unsupported intervals return HTTP 422.

Both `interval=1h` and `interval=60` use the same cache entry and return `data.interval` as
`"60"`. On success, `data.records` contains candles in chronological order with UTC
timestamps, and `data.source` is `live` or `cache`. The exchange may return fewer candles
than the requested limit. Set `use_cache=false` to bypass both cache reads and writes.

There are two helper endpoints for cache management:

- `GET /api/data/cache` returns the cache status.
- `DELETE /api/data/cache` clears the cache.

#### List Symbols

```http
GET /api/data/symbols?exchange=bybit
```

**Response:**

```json
{
    "exchange": "bybit",
    "symbols": ["BTCUSDT", "ETHUSDT", "..."],
    "count": 123
}
```

---

### Strategies

#### List Strategies

```http
GET /api/strategies
```

The response includes a `strategies` list with each registered strategy's `name`, `version`,
and `parameters` schema. The service uses the same registry as the CLI. The built-ins are
`wavelet_reversal`, `ma_crossover`, `rsi`, and `bollinger_bands`.

#### Generate Signal

```http
POST /api/strategies/{strategy_name}/signal?symbol=BTCUSDT
```

The only query parameter is `symbol`, which defaults to `BTCUSDT`. The service fetches
recent one-minute spot candles directly from Bybit's public API and runs the named
strategy with its default parameters. It uses the configured Bybit environment
(testnet by default) and requires no API keys.

On success, `signal` contains `strategy_name`, `symbol`, `should_enter`, `direction`,
`confidence` and a UTC `timestamp`. The confidence is the strategy's score.
Check `should_enter` for the decision. A value of `false` is a successful evaluation
that produces no trade event.

The service publishes `trade.signal` only for an entry with a specific `long` or
`short` direction. Unknown strategies, missing candles, failed evaluations and
ambiguous entries return `success: false` with an `error` and publish no signal.
This endpoint does not place orders.

---

### Execution

All execution endpoints forward to `ExecutionClient` over NNG; their response shapes are whatever the execution service returns. The accepted request bodies and query parameters defined in FastAPI are:

#### Place Order

```http
POST /api/execution/orders
```

**Request body fields:**

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `symbol` | string | Yes | Trading pair |
| `side` | string | Yes | `"buy"` or `"sell"` |
| `quantity` | number | Yes | Quantity in base-asset units |
| `order_type` | string | No | Defaults to `"market"` |
| `price` | number | No | Limit price |

There is no `stop_loss` / `take_profit` field at this layer.

#### Order limits

Configure limits when constructing the execution service. They apply to
every client of that service. Both are optional and disabled by default.

```python
from dgbit_services import ExecutionService

service = ExecutionService(
    exchange="simulated",
    testnet=True,
    max_order_qty={"ETHUSDT": 0.5},
    max_order_notional=1000,
)
```

- `max_order_qty` caps the base quantity for each listed symbol. Symbol
  matching ignores case. Unlisted symbols have no quantity cap.
- `max_order_notional` caps quantity times limit price in the pair's quote
  currency. The service compares the same numeric cap across pairs without
  converting currencies. It checks the submitted order before execution.

Limits are inclusive. Accepted orders keep their requested quantity.
The legacy `default_quantity` and `risk_per_trade` settings no longer resize
orders. A limit violation returns `success: false`, `status: "rejected"` and
an `error` naming the limit. Check the response body even on HTTP 200.

!!! warning "Market orders and position closes"
    With a notional cap, only limit and stop-limit orders with a positive
    limit price can pass the check. Market and stop-market orders have no
    fixed price, even if the request includes a price hint. This also blocks
    market orders generated by `/api/execution/positions/close`. The service
    checks all proposed closes against the limits before submitting any.

#### Other endpoints

| Endpoint | Method | Notes |
|----------|--------|-------|
| `/api/execution/orders` | GET | Optional `symbol`, `status` query params |
| `/api/execution/orders/{order_id}` | GET | Fetch a single order |
| `/api/execution/orders/{order_id}` | DELETE | Cancel an order; requires `symbol` query param |
| `/api/execution/positions` | GET | Optional `symbol` filter |
| `/api/execution/balance` | GET | Account balance |
| `/api/execution/positions/close` | POST | Body: `{symbol, side}` (`side` defaults to `"both"`) |
| `/api/execution/ping` | GET | Health-checks the execution service |

---

## Error Handling

### Error Response Format

```json
{
    "detail": "Error description",
    "status_code": 400
}
```

### Common Error Codes

| Code | Description |
|------|-------------|
| 400 | Bad Request - Invalid parameters |
| 404 | Not Found - Resource doesn't exist |
| 422 | Validation Error - Invalid request body |
| 500 | Internal Server Error |

### Example Error

```http
POST /api/backtests
Content-Type: application/json

{"limit": -1}
```

```json
{
    "detail": [
        {
            "loc": ["body", "limit"],
            "msg": "ensure this value is greater than 0",
            "type": "value_error.number.not_gt"
        }
    ],
    "status_code": 422
}
```

## Rate Limiting

There is no built-in rate limiting. Apply it at a reverse proxy (nginx, traefik) or in custom middleware.

## Pagination

`GET /api/jobs` accepts a `limit` query parameter (1-100, default 50). There is no `offset` parameter in the current build.

# AGENTS.md

Notes for coding agents (and humans) working on dgbit, a Python framework to backtest crypto trading strategies on Bybit data and run them via a REST and WebSocket API.

## Commands

These match `.github/workflows/test.yml` (Python 3.11 and 3.12):

```sh
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"                      # installs dgbit-api/src and dgbit-api/shared/python
ruff check .                                 # lint (must pass in CI)
cd dgbit-api && pytest tests/ -v --tb=short  # all tests, offline except a few that skip on network errors
pytest tests/test_bybit_v5.py                # one file
mypy dgbit-api/src --ignore-missing-imports  # informational only; CI ignores the result
```

Docs (`.github/workflows/docs.yml`):

```sh
pip install -e ".[docs]"
cd documentation && mkdocs build --strict
```

Docker (`.github/workflows/docker.yml` builds both images; it pushes only when registry secrets are set):

```sh
docker build --target production -t dgbit-api .
docker build --target production -t dgbit-ui dgbit-ui
```

UI: `cd dgbit-ui && npm ci && npm run build` (Vue 3 + Vite; there are no UI tests yet).

## Layout

- `dgbit-api/shared/python/dgbit_core/`: core trading logic shared by API and workers
  - `backtesting/backtester.py`: in-memory backtester and Plotly report
  - `trading/strategy.py`: `BaseStrategy`, `WaveletReversalStrategy`, `strategy_registry`; `trading/examples.py`: MA crossover, RSI, Bollinger
  - `data/data_fetcher.py` (`BybitDataFetcher`, used in the README quick start) and `data/fetcher.py`
  - `models/predictor.py`: wavelet predictor
- `dgbit-api/src/dgbit_data/`: market data service
  - `adapters/`: exchange adapters. `bybit.py` (pybit 5.x, V5 API) is the primary one; `binance.py`, `okx.py`, `coinbase.py` use ccxt
  - `models.py` (pydantic messages, `KlineData`), `cache.py` (Parquet cache), `service.py` (NNG data service), `client.py`
- `dgbit-api/src/dgbit_services/`: NNG service bus (`events.py`, `jobs.py`, `strategy.py`, `execution.py`, `orchestrator.py`). `execution.py` still uses the pre-V5 pybit API (see the issues).
- `dgbit-api/src/dgbit_api/`: FastAPI app (`main.py`, `api/routes.py`), Tortoise ORM models, backtest worker
- `dgbit-api/src/dgbit_cli/`: the `dgbit` click CLI
- `dgbit-api/tests/`: pytest suite
- `dgbit-ui/`: Vue 3 dashboard
- `documentation/`: mkdocs site published at https://docs.cryptuon.com/dgbit/. `docs/`: internal design notes.

## Conventions

- Bybit calls go through `pybit.unified_trading.HTTP` (V5). Before using a pybit method, check it exists in the pinned pybit version; in pybit 5.18 `HTTP.get_orders` is the P2P order list, not trading orders.
- Quantities in dgbit are base-asset amounts. Timestamps passed to adapters are milliseconds or `datetime`.
- Tests must not need network access, API keys or a funded account. Mock pybit with `Mock(spec=HTTP)` (see `tests/test_bybit_v5.py`) so calls to methods pybit does not have fail.
- Never place real orders in tests or examples. Default to `testnet=True`.
- Logging uses `loguru`. Errors from adapters are logged and returned as empty/`REJECTED` results; keep that contract unless an issue says otherwise.
- Keep GitHub Actions pinned by commit SHA, as in the existing workflows.
- Add tests for behaviour changes.

## Do not touch

- Performance, latency or return claims in `README.md`, `ROADMAP.md` or the docs. Do not add figures without a reproducible benchmark in the repo.
- `.github/workflows/publish.yml` and the Docker push logic unless the issue is about releases; they publish with maintainer credentials.
- `dgbit-api/poetry.lock` and `dgbit-ui/package-lock.json` beyond what your change needs.
- Real API keys, `.env` files, wallets. Never commit them.

## Picking work

- Look for issues labelled [`agent-ready`](https://github.com/cryptuon/dgbit/issues?q=is%3Aissue+is%3Aopen+label%3Aagent-ready): they name the files involved and list "Done when" criteria.
- All open work is on the roadmap board: https://github.com/orgs/cryptuon/projects/1
- Comment on the issue to claim it, keep the PR to one issue, and link it with `Fixes #N`.
- See `CONTRIBUTING.md` for the PR flow.

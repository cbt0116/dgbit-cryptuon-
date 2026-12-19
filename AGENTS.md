# AGENTS.md

Notes for coding agents (and humans) working on dgbit, a Python framework to backtest crypto trading strategies on Bybit data and run them via a REST and WebSocket API.

## Commands

These match `.github/workflows/test.yml` on Python 3.11, 3.12 and 3.13.

```sh
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"                      # installs dgbit-api/src and dgbit-api/shared/python
ruff check .                                 # lint (must pass in CI)
cd dgbit-api && pytest tests/ -v --tb=short --disable-socket --allow-unix-socket \
  --cov=dgbit_api --cov=dgbit_services --cov=dgbit_data --cov=dgbit_core --cov-report=term-missing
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
- `dgbit-api/src/dgbit_services/` contains the NNG service bus (`events.py`, `jobs.py`, `strategy.py`, `execution.py`, `orchestrator.py`). The execution service wraps `dgbit_data`'s synchronous Bybit V5 adapter with `asyncio.to_thread`.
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

## Agent plugin (skills for people using dgbit)

`.claude-plugin/`, `skills/` and `commands/` make this repository a Claude Code plugin and its own marketplace; Codex reads the same `.claude-plugin/marketplace.json`. They are for agents *using* dgbit to write and backtest strategies, not for changing dgbit. User docs: `documentation/docs/guides/coding-agents.md`; summary for agents: `llms.txt`.

- `skills/dgbit-strategy/SKILL.md`: write a `BaseStrategy`, load candles without keys, run `Backtester`. `skills/dgbit-review/SKILL.md`: check a result against the backtester's known problems (#32 and its sub-issues).
- `commands/doctor.md` must stay free of side effects: no network, no files written, no orders, no key values printed. `commands/backtest.md` runs the two skills.
- The skills name current bugs and their issues (#19 to #24, #27, #31, PR #37). When you fix one of them, update the skills, `llms.txt` and the docs page in the same PR.
- Safety rules in the skills are not optional: backtest-only by default, explicit user confirmation before any order (testnet included), never handle API keys in prompts or files. Do not weaken them.
- `.mcp.json` launches the optional `dgbit-mcp` stdio server. Keep its tools read-only, cached-only and free of exchange keys. Install `.[dev,mcp]` to run the in-process tests.
- Check the plugin with `claude plugin validate .` and keep `plugin.json` and `marketplace.json` valid JSON.

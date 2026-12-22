# Changelog

All notable changes to dgbit will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.1.1]

Alpha release for local backtesting, cached research, and simulated paper
trading. Use Bybit testnet for exchange verification. End-to-end live execution
is still being ported to V5 ([#3](https://github.com/cryptuon/dgbit/issues/3))
and API authentication is in progress ([#4](https://github.com/cryptuon/dgbit/issues/4)).
Docker registry publishing is tracked in [#10](https://github.com/cryptuon/dgbit/issues/10).

**Token:** none. This project has no token, and none is planned.

### Added
- Read-only MCP server for cached backtests (#60)
- Add the MCP Registry manifest, read-only tool annotations, and the `dgbit mcp` launcher (#101)
- Export offline Shadowdesk proposals from backtests with `dgbit backtest export-shadowdesk` (#102)
- Paper trading: simulated confirmed candles with locally logged fills (#67), relayed to a dedicated WebSocket (#68)
- Job status changes streamed to the dashboard (#55)
- Runnable examples and a troubleshooting guide (#56); contributing guide (#72)
- Offline backtest comparison against backtesting.py (#59) and a wavelet-vs-random-entry research study (#70)
- Import locally downloaded Freqtrade candles into a Bybit cache (#95)
- Document using dgbit and Bybit MCP in one client (#97)
- Report probabilistic and deflated Sharpe for marked backtest equity (#98)

### Fixed
- Backtests account for position sizes, fill costs and marked equity (#62), respect short exit levels (#41) and honour per-job settings (#51)
- Bybit: spot positions handled, only confirmed derivative fills reported (#54); closed V5 candles delivered once, in order (#66); testnet settings honoured everywhere (#43)
- Order execution rejects orders above configured limits instead of resizing them (#57)
- RSI and Bollinger strategies buy oversold markets (#44); wavelet predictor scores the finest detail band (#73)
- CLI uses the strategy registry, `trade order --type` works, errors exit non-zero (#45); README quick start and console scripts work (#47)
- Docker image installs the API from the root project (#69)
- Missing import for `get_api_client` in routes.py
- Incorrect method call `get_performance_metrics()` in backtest_runner.py
- JSON serialization using `json.dumps()` instead of `str()` in models.py

### Changed
- Updated README with badges and SEO-optimized content

### Security
- Docker Compose binds the API and dashboard ports to localhost only (#76)

## [0.1.0] - 2026-04-15

The PyPI source distribution matches the packaged files at
[`5f0dd4b`](https://github.com/cryptuon/dgbit/commit/5f0dd4b84c6e7e96a43ab4c2c3f46f18d3949668).

### Added
- Initial release of dgbit trading framework
- FastAPI REST API with endpoints for:
  - Backtesting (`/api/backtests`)
  - Job management (`/api/jobs`)
  - Market data (`/api/data`)
  - Strategies (`/api/strategies`)
  - Execution (`/api/execution`)
- Trading strategies:
  - Wavelet Reversal Strategy
  - MA Crossover Strategy
  - RSI Strategy
  - Bollinger Bands Strategy
- Backtesting engine with:
  - In-memory simulation
  - Train/test splitting
  - Performance metrics
  - Interactive Plotly reports
- Service bus architecture using NNG:
  - Command bus (REQ/REP)
  - Event bus (PUB/SUB)
  - Job queue (PUSH/PULL)
- Vue 3 frontend dashboard
- Position and order management
- Bybit API integration via pybit
- SQLite persistence for jobs
- WebSocket support for real-time events
- PyPI packaging, Docker and Compose configuration, MkDocs documentation, and GitHub Actions workflows.

### Dependencies
- Python 3.11+
- FastAPI 0.115+
- Pandas 2.1+
- PyWavelets 1.5+
- pynng 0.8+

---

## Version History

| Version | Date | Highlights |
|---------|------|------------|
| 0.1.0 | 2026-04-15 | Initial PyPI release |

## Upgrading

```bash
pip install --upgrade dgbit
```

Or with Docker:

```bash
git pull
docker compose build
docker compose up -d
```

The canonical changelog is [`CHANGELOG.md`](https://github.com/cryptuon/dgbit/blob/main/CHANGELOG.md) at the repo root; the table above is a mirror.

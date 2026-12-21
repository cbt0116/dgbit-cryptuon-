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
- Missing import for `get_api_client` in `dgbit-api/src/dgbit_api/api/routes.py`
- Incorrect method call `get_performance_metrics()` in `dgbit-api/src/dgbit_api/workers/backtest_runner.py` - now correctly uses `result.metrics`
- JSON serialization using `json.dumps()` instead of `str()` in `dgbit-api/src/dgbit_api/db/models.py`

### Changed
- Updated the PyPI summary, classifiers, and keywords to reflect dgbit's alpha status and focus on backtesting and Bybit V5 market data.
- Updated README.md with badges, SEO-optimized content for traders, and professional structure

### Security
- Docker Compose binds the API and dashboard ports to localhost only (#76)

## [0.1.0] - 2026-04-15

The PyPI source distribution matches the packaged files at
[`5f0dd4b`](https://github.com/cryptuon/dgbit/commit/5f0dd4b84c6e7e96a43ab4c2c3f46f18d3949668).

### Added
- Initial release of dgbit trading framework
- FastAPI REST API with comprehensive endpoints
- Trading strategies: Wavelet Reversal, MA Crossover, RSI, Bollinger Bands
- Backtesting engine with interactive Plotly reports
- Service bus architecture using NNG
- Vue 3 frontend dashboard
- Bybit API integration
- SQLite persistence for jobs
- WebSocket support for real-time events
- PyPI packaging, Docker and Compose configuration, MkDocs documentation, and GitHub Actions workflows.

# Changelog

All notable changes to dgbit will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- Read-only MCP server for cached backtests (#60)
- Paper trading: simulated confirmed candles with locally logged fills (#67), relayed to a dedicated WebSocket (#68)
- Job status changes streamed to the dashboard (#55)
- Runnable examples and a troubleshooting guide (#56); contributing guide (#72)
- Offline backtest comparison against backtesting.py (#59) and a wavelet-vs-random-entry research study (#70)
- PyPI package publishing support with `pyproject.toml` at root level
- Docker and docker-compose configuration for easy deployment
- Comprehensive MkDocs documentation at `documentation/`
- GitHub Actions CI/CD workflows for testing, docs, PyPI, and Docker
- LICENSE file (MIT)
- MANIFEST.in for package distribution
- .dockerignore for efficient Docker builds
- Frontend Dockerfile and nginx configuration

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

## [0.1.0] - 2026-01-05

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

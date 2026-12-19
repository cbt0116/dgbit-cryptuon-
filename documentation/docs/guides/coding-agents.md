# Coding Agents (Claude Code, Codex, Cursor, Gemini)

The dgbit repository is also a plugin for Claude Code and OpenAI Codex. With it, you can ask a
coding agent to write a strategy, backtest it on Bybit candles and review the result, and the
agent follows dgbit's real API and known limits instead of guessing.

!!! danger "Backtest-only by default"
    dgbit can place orders on Bybit. The plugin's skills do not. They work on historical candles,
    never read or ask for API keys, and tell the agent not to call `dgbit trade`, the
    `/api/execution/*` routes or any order method unless you ask for that exact action, and to
    show the venue, testnet or mainnet, symbol, side and size and wait for your confirmation
    before any order, testnet included.

    Keep exchange keys out of prompts, chat and files the agent writes. If you trade at all, set
    `BYBIT_API_KEY` and `BYBIT_API_SECRET` yourself in your environment or `.env`, use testnet
    keys, and read the [Live Trading](live-trading.md) status note first: live execution is
    experimental. The execution service defaults to simulation. The Bybit V5
    path has offline tests with mocked pybit. Its presence never authorises
    an agent to submit an order.

## What you get

| Harness | What you get | Setup |
|---|---|---|
| Claude Code | Two skills, `/dgbit:backtest` and `/dgbit:doctor` | [Plugin](#claude-code) |
| OpenAI Codex CLI | The same skills | [Plugin](#codex) |
| Cursor, Gemini CLI, VS Code agent mode | The rules, from a snippet in your project's `AGENTS.md` | [Snippet](#other-agents) |

The optional [read-only MCP server](mcp.md) lists strategies, describes their
settings, checks cache coverage and runs backtests on cached Bybit candles.
The plugin includes a launcher. Install the MCP extra in the active environment
before enabling it.

| Component | Name | Use |
|---|---|---|
| Skill | `dgbit-strategy` | Write a `BaseStrategy` subclass, load candles without keys, run `Backtester`, iterate within a budget |
| Skill | `dgbit-review` | Check a result against the backtester's known biases (fees, sizing, drawdown, shorts), the data and the search |
| Command | `/dgbit:backtest <idea>` | Write, backtest and review one idea |
| Command | `/dgbit:doctor` | Check the install with an offline backtest on synthetic candles; no network, no keys, no files |

## Install dgbit

The plugin does not install dgbit. In the Python environment your agent uses:

```bash
pip install dgbit          # Python 3.11+
dgbit --help
```

or, from a clone, `pip install -e ".[dev]"`.

## Claude Code

```bash
claude plugin marketplace add cryptuon/dgbit
claude plugin install dgbit@dgbit
```

or inside a session:

```text
/plugin marketplace add cryptuon/dgbit
/plugin install dgbit@dgbit
```

The marketplace is the dgbit repository itself (`.claude-plugin/marketplace.json`). Start a new
session in your project and run `/dgbit:doctor`. To try a local checkout without installing it:
`claude --plugin-dir /path/to/dgbit`.

Claude loads the skills when a request matches them, so "backtest a 20-hour momentum entry on
BTCUSDT" is enough.

## Codex

Codex reads the same marketplace file:

```bash
codex plugin marketplace add cryptuon/dgbit
codex plugin add dgbit@dgbit
```

The skills appear as `dgbit:dgbit-strategy` and `dgbit:dgbit-review`; pick one from `/skills` or
by typing `$`, or describe the task. To use the skills without the plugin, copy them:

```bash
git clone --depth 1 https://github.com/cryptuon/dgbit /tmp/dgbit-src
mkdir -p ~/.agents/skills && cp -R /tmp/dgbit-src/skills/dgbit-* ~/.agents/skills/
```

The `AGENTS.md` at the root of the dgbit repository is for agents changing dgbit itself, not for
using it.

## Other agents

Cursor, Gemini CLI, VS Code agent mode and most other agents read an `AGENTS.md` (or their own
rules file) in your project. Paste this into it:

```markdown
## Backtesting with dgbit

- Backtest only. Never place orders (`dgbit trade`, `/api/execution/*`, `create_order`,
  `close_position`) unless I ask for that exact action; before any order, testnet included,
  show the venue, testnet or mainnet, symbol, side, type, size and price and wait for my "yes".
- Never ask for, read, print or write API keys. Candles are public:
  `BybitDataFetcher(testnet=False).get_kline_data(symbol, interval="60", limit=1000)`
  needs none and explicitly selects mainnet market prices. Fetchers otherwise read
  `BYBIT_TESTNET` (true when unset, after the #26 fix).
  Do not use `dgbit data klines` for research; it reads testnet prices.
- Strategies subclass `dgbit_core.trading.BaseStrategy` and implement
  `generate_signal(data) -> float`. Register with `strategy_registry.register`.
  If the default direction is `BOTH`, override `should_enter` to select `LONG` or
  `SHORT` per entry. An entry with `BOTH` raises `ValueError`. Set `take_profit_pct`
  and `stop_loss_pct`. Since the #22 fix, short stops use the candle high and short
  targets use the low. Stop-loss takes precedence unless finer bars resolve a tie.
- Import `Backtester` and `BacktestConfig` from `dgbit_core.backtesting.backtester`, set
  `bt.strategy = create_strategy(name, ...)` (the default is the wavelet strategy) and call
  `bt.run(df)`. By default the last 30% of rows form the test set. Report fees,
  slippage, position sizing and any open position at the final close.
- Count every variant you try and report all of them. A backtest is not a reason to trade.
```

## Known limits

These affect what an agent can do today; the skills tell it about each one.

- Older versions could crash on the first exit. Run `/dgbit:doctor` to check an installation.
- [REST backtest jobs](../api/rest-api.md#schedule-backtest) accept `strategy`,
  `strategy_params`, `interval`, `limit`, `initial_capital` and `transaction_fee` without
  API keys. Check the saved settings when reviewing jobs from versions before the
  [#27 fix](https://github.com/cryptuon/dgbit/issues/27), which ignored these inputs.
- Check the [backtesting assumptions](backtesting.md#size-and-costs). After
  [#32](https://github.com/cryptuon/dgbit/issues/32), equity includes open PnL,
  drawdown uses running peaks and closed trades include both fees. Check the
  installed revision before comparing old reports. Funding, gap fills and
  partial fills remain outside this model. Earlier equity curves omitted
  losses inside open trades.
- [Paper trading](paper-trading.md) simulates fills locally. Keep agent sessions backtest-only unless the user explicitly requests a paper session. All existing order confirmation rules still apply.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `ImportError: cannot import name 'Backtester' from 'dgbit_core.backtesting'` | Releases before the [#21](https://github.com/cryptuon/dgbit/issues/21) fix do not re-export it. Upgrade, or import from `dgbit_core.backtesting.backtester`. |
| `TypeError: unsupported operand type(s) for -: 'NoneType' and 'float'` | The exit bug fixed in PR [#37](https://github.com/cryptuon/dgbit/pull/37). Upgrade once it is released. |
| `ValueError: Strategy '...' is already registered` | The strategy's `metadata.name` is taken, often by registering twice in one session. Use a new name or restart the interpreter. |
| The skills do not appear | Run `/plugin` (Claude Code) or `/skills` (Codex) and check that `dgbit@dgbit` is installed and enabled, then start a new session. |

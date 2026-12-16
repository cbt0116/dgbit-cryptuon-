---
description: Check that dgbit is installed and can backtest, without network access, orders or keys
allowed-tools: Bash(dgbit --help), Bash(python -c:*), Bash(python3 -c:*)
---

Check the dgbit setup and report each step as ok or failed, with the fix for anything that failed. Do not fetch data, start services, place orders, or read or print any API key or secret.

1. Run `dgbit --help`. If the command is missing, the fix is `pip install dgbit` (Python 3.11+), or `pip install -e ".[dev]"` from a clone of https://github.com/cryptuon/dgbit. Stop here if it is missing.
2. Run `python -c "import dgbit_core.trading as t; print(sorted(t.list_available_strategies()))"`. Expect `bollinger_bands`, `ma_crossover`, `rsi` and `wavelet_reversal`. (`dgbit strategy list` prints nothing on current releases, issue #20; that is not a setup problem.)
3. Run an offline backtest on synthetic candles; it writes no files:

   ```sh
   python -c "
   import numpy as np, pandas as pd
   from dgbit_core.backtesting.backtester import Backtester, BacktestConfig
   from dgbit_core.trading import create_strategy
   n = 600; c = 100 * np.exp(np.cumsum(np.random.default_rng(0).normal(0, 0.004, n)))
   df = pd.DataFrame({'timestamp': pd.date_range('2024-01-01', periods=n, freq='h'), 'open': c, 'high': c * 1.003, 'low': c * 0.997, 'close': c, 'volume': 1.0})
   bt = Backtester(BacktestConfig()); bt.strategy = create_strategy('ma_crossover', take_profit_pct=0.01, stop_loss_pct=0.01)
   try:
       print('ok', bt.run(df).metrics['total_trades'], 'trades')
   except TypeError as e:
       print('exit bug (#37):', e)
   "
   ```

   `ok` means the backtester works. `exit bug (#37)` means this dgbit version crashes on the first exit; tell the user that PR #37 fixes it and that backtests with exits fail until they upgrade. Any other error is a setup problem: report it.
4. Check, without printing values, whether `BYBIT_API_KEY` or `BYBIT_API_SECRET` is set: `python -c "import os; print({k: bool(os.environ.get(k)) for k in ('BYBIT_API_KEY', 'BYBIT_API_SECRET')})"`. Backtests do not need them. If they are set, remind the user that the dgbit skills never trade, and that any order needs their explicit confirmation.

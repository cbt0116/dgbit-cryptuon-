"""Compare dgbit fills and metrics with an independent backtesting.py replay.

Both engines trade the signal close (backtesting.py defaults to next open).
The first eligible exit is on the following bar, with stop before target if
both are touched. A gap through a level can fill at the open in backtesting.py
but dgbit uses the level with zero slippage. Both engines run without fees to
isolate fill timing, sizing and equity accounting.
"""

from pathlib import Path

import pandas as pd
import pytest
from backtesting import Strategy
from backtesting.lib import FractionalBacktest, crossover

from dgbit_core.backtesting import BacktestConfig, Backtester, BacktestResult
from dgbit_core.trading.position import PositionSide
from dgbit_core.trading.strategy import BaseStrategy, TradeDirection

FAST, SLOW = 8, 24
TARGET, STOP = 0.02, 0.01
CASH = 1_000_000
ENTRY_CUTOFF = pd.Timestamp("2024-03-30", tz="UTC")
# Absolute tolerances in USDT and unit fractions. FractionalBacktest rounds
# each position down to whole satoshis while dgbit compounds the full balance.
PRICE_TOL = 1e-7
METRIC_TOL = 1e-8
FIXTURE = Path(__file__).parent / "data" / "btcusdt_1h.csv"
ISSUE_32 = "https://github.com/cryptuon/dgbit/issues/32"
# The marked-equity model in #32 also exposes the final position on the result.
LEGACY_EQUITY = not hasattr(BacktestResult, "open_position")


class DgbitCross(BaseStrategy):
    """Signed signal on a strict change of side between the two moving averages."""

    def __init__(self, entry_cutoff: pd.Timestamp):
        super().__init__(take_profit_pct=TARGET, stop_loss_pct=STOP)
        self.entry_cutoff = entry_cutoff

    def generate_signal(self, data: pd.DataFrame) -> float:
        if len(data) <= SLOW or data["timestamp"].iat[-1] >= self.entry_cutoff:
            return 0.0
        closes = data["close"].tail(SLOW + 1)
        spread = closes.rolling(FAST).mean() - closes.rolling(SLOW).mean()
        previous, current = spread.iloc[-2:]
        if previous < 0 < current:
            return 1.0
        if previous > 0 > current:
            return -1.0
        return 0.0

    def should_enter(self, data: pd.DataFrame) -> tuple[bool, float, TradeDirection]:
        signal = self.generate_signal(data)
        side = TradeDirection.SHORT if signal < 0 else TradeDirection.LONG
        return signal != 0, abs(signal), side


class ReferenceCross(Strategy):
    entry_cutoff = None  # backtesting.py sets this parameter in run()

    def init(self):
        def sma(period):
            return self.data.Close.s.rolling(period).mean()

        self.fast = self.I(sma, FAST)
        self.slow = self.I(sma, SLOW)

    def next(self):
        if self.position or self.data.index[-1] >= self.entry_cutoff:
            return
        price = self.data.Close[-1]
        if crossover(self.fast, self.slow):
            self.buy(tp=price * (1 + TARGET), sl=price * (1 - STOP))
        elif crossover(self.slow, self.fast):
            self.sell(tp=price * (1 - TARGET), sl=price * (1 + STOP))


@pytest.fixture(scope="module")
def candles():
    # Binance spot monthly BTCUSDT 1h klines, Jan-Mar 2024. Keep the first
    # six fields and convert the opening time from milliseconds to UTC.
    data = pd.read_csv(FIXTURE, parse_dates=["timestamp"])
    expected = pd.date_range("2024-01-01", "2024-04-01", inclusive="left", freq="h", tz="UTC")
    assert pd.DatetimeIndex(data.timestamp).equals(expected)
    return data


def run_engines(candles: pd.DataFrame, entry_cutoff: pd.Timestamp):
    reference = FractionalBacktest(
        candles.set_index("timestamp").rename(columns=str.title),
        ReferenceCross,
        cash=CASH,
        commission=0,
        trade_on_close=True,
        exclusive_orders=True,
        fractional_unit=1e-8,
    ).run(entry_cutoff=entry_cutoff)
    engine = Backtester(
        BacktestConfig(initial_capital=CASH, train_split=0, transaction_fee=0),
        strategy=DgbitCross(entry_cutoff),
    )
    result = engine.run(candles.assign(symbol="BTCUSDT"))
    return result, engine.positions, reference


@pytest.fixture(scope="module")
def replay(candles):
    # Reserve the last 48 hours for exits. Both accounts must end flat.
    return run_engines(candles, ENTRY_CUTOFF)


def test_closed_trades_match(replay):
    result, positions, reference = replay
    trades = reference["_trades"]
    assert not reference["_strategy"].trades
    assert result.metrics["total_trades"] == reference["# Trades"] == len(trades) == 67
    assert (trades.Size > 0).any() and (trades.Size < 0).any()
    for entry, exit_, position, expected in zip(
        result.trades[::2], result.trades[1::2], positions, trades.itertuples(), strict=True
    ):
        assert (entry.action, exit_.action) == ("entry", "exit")
        assert position.side == (PositionSide.LONG if expected.Size > 0 else PositionSide.SHORT)
        assert exit_.exit_type == ("take_profit" if expected.PnL > 0 else "stop_loss")
        assert entry.timestamp == expected.EntryTime
        assert exit_.timestamp == expected.ExitTime
        assert entry.price == pytest.approx(expected.EntryPrice, abs=PRICE_TOL)
        assert exit_.price == pytest.approx(expected.ExitPrice, abs=PRICE_TOL)


def test_total_return_matches(replay):
    result, _, reference = replay
    assert result.metrics["total_return"] == pytest.approx(
        reference["Return [%]"] / 100, abs=METRIC_TOL
    )


@pytest.mark.parametrize("march_only", [False, True], ids=["full-quarter", "march"])
def test_drawdown_matches(replay, candles, march_only):
    # In March the trough precedes a higher peak. Only the shorter replay
    # distinguishes a running peak from the global-peak bug in #24.
    if march_only:
        march = candles.loc[candles.timestamp.dt.month == 3]
        replay = run_engines(march, ENTRY_CUTOFF)
    result, _, reference = replay
    equity = reference["_equity_curve"].Equity
    if LEGACY_EQUITY:
        # Only inception and exits represent realised capital in both engines.
        equity = equity.iloc[[0, *reference["_trades"].ExitBar]]
    else:
        marked = [point["capital"] / CASH for point in result.equity_curve]
        assert marked == pytest.approx((equity / CASH).tolist(), abs=METRIC_TOL)
    drawdown = (1 - equity / equity.cummax()).max()
    assert result.metrics["max_drawdown"] == pytest.approx(drawdown, abs=METRIC_TOL)


@pytest.mark.xfail(
    LEGACY_EQUITY,
    strict=True,
    raises=AssertionError,
    reason=f"Open losses missing from equity, {ISSUE_32}",
)
def test_mark_to_market_drawdown_matches(replay):
    result, _, reference = replay
    # backtesting.py reports a negative percentage, dgbit a positive fraction.
    expected = -reference["Max. Drawdown [%]"] / 100
    assert result.metrics["max_drawdown"] == pytest.approx(expected, abs=METRIC_TOL)


@pytest.mark.xfail(
    LEGACY_EQUITY,
    strict=True,
    raises=AssertionError,
    reason=f"Open position omitted at end, {ISSUE_32}",
)
def test_return_with_open_position_matches(candles):
    # With entries enabled through March 31 the last position stays open.
    with pytest.warns(UserWarning, match="Some trades remain open"):
        result, _, reference = run_engines(candles, pd.Timestamp("2024-04-01", tz="UTC"))
    assert result.metrics["total_return"] == pytest.approx(
        reference["Return [%]"] / 100, abs=METRIC_TOL
    )

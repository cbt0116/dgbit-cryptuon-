"""Submit explicitly approved spot comparisons to the Bybit demo venue."""

import os
import time
from collections.abc import Callable
from decimal import ROUND_DOWN, Decimal
from uuid import uuid4

import click

from dgbit_data.adapters.base import ExchangeConfig
from dgbit_data.adapters.bybit import BybitAdapter
from dgbit_services.base import Event, EventType

_TERMINAL = {"Filled", "Cancelled", "PartiallyFilledCanceled", "Rejected", "Deactivated"}


def demo_adapter() -> BybitAdapter:
    """Require isolated demo credentials and refuse mixed environments."""
    if os.getenv("BYBIT_DEMO", "").strip().lower() != "true":
        raise click.UsageError("--demo requires BYBIT_DEMO=true")
    if os.getenv("BYBIT_TESTNET", "false").strip().lower() != "false":
        raise click.UsageError("Unset BYBIT_TESTNET or set it to false for Bybit Demo Trading")
    if os.getenv("BYBIT_API_KEY") or os.getenv("BYBIT_API_SECRET"):
        raise click.UsageError("Unset the general Bybit credentials before using demo mode")
    key = os.getenv("BYBIT_DEMO_API_KEY", "")
    secret = os.getenv("BYBIT_DEMO_API_SECRET", "")
    if not key or not secret:
        raise click.UsageError("Set BYBIT_DEMO_API_KEY and BYBIT_DEMO_API_SECRET for the demo account")
    return BybitAdapter(ExchangeConfig(api_key=key, api_secret=secret, testnet=False, demo=True))


class DemoSpotComparison:
    """Mirror long-only simulated fills with demo market orders after approval."""

    def __init__(self, adapter: BybitAdapter, symbol: str):
        if not adapter.config.demo or adapter.category != "spot":
            raise ValueError("A demo-only spot adapter is required")
        self.adapter = adapter
        self.symbol = symbol
        self.holdings = Decimal(0)
        self.step: Decimal | None = None
        self.base_coin = ""

    def _spot_filters(self, session) -> None:
        response = session.get_instruments_info(category="spot", symbol=self.symbol)
        rows = response.get("result", {}).get("list", [])
        if response.get("retCode") != 0 or not rows or rows[0].get("symbol") != self.symbol:
            raise click.ClickException("Could not verify Bybit demo spot instrument")
        self.base_coin = rows[0]["baseCoin"]
        step = Decimal(rows[0]["lotSizeFilter"]["basePrecision"])
        if not step.is_finite() or step <= 0 or not self.base_coin:
            raise click.ClickException("Demo spot instrument has invalid quantity metadata")
        self.step = step

    def submit(self, simulated: Event, log: Callable[[dict], None]) -> None:
        fields = simulated.data
        if fields["symbol"] != self.symbol or fields["side"] != "long":
            raise click.ClickException("Demo comparison supports long-only spot signals")
        buying = simulated.event_type == EventType.TRADE_ENTERED.value
        if not buying and simulated.event_type != EventType.TRADE_EXITED.value:
            raise click.ClickException("Unexpected paper event")
        session = self.adapter._get_session()
        if self.step is None:
            self._spot_filters(session)
        step = self.step
        if buying and self.holdings >= step:
            raise click.ClickException("An earlier demo position still has base units to reconcile")
        quantity = Decimal(str(fields["quantity"])) if buying else self.holdings
        quantity = (quantity / step).to_integral_value(rounding=ROUND_DOWN) * step
        if quantity <= 0:
            raise click.ClickException("Demo order rounds to zero at the instrument quantity step")

        side = "Buy" if buying else "Sell"
        qty = format(quantity, "f")
        click.confirm(f"Submit demo {side.lower()} of {qty} {self.symbol}?", abort=True)
        order_link = uuid4().hex
        entry = {
            "source": "bybit_demo",
            "paper_event_type": simulated.event_type,
            "timestamp": simulated.timestamp.isoformat(),
            "symbol": self.symbol,
            "side": side,
            "requested_quantity": qty,
            "simulated_price": fields["price"],
            "simulated_quantity": fields["quantity"],
            "order_link_id": order_link,
        }
        log({**entry, "status": "submitting"})
        try:
            response = session.place_order(
                category="spot", symbol=self.symbol, side=side, orderType="Market",
                qty=qty, marketUnit="baseCoin", isLeverage=0, timeInForce="IOC",
                orderLinkId=order_link,
            )
            if response.get("retCode") != 0:
                log({**entry, "status": "rejected", "exchange_code": response.get("retCode")})
                raise click.ClickException("Bybit rejected the demo order")
            order_id = response["result"]["orderId"]
            entry["order_id"] = order_id
            log({**entry, "status": "acknowledged"})
            order = self._final_order(session, order_id)
            filled = Decimal(order["cumExecQty"])
            fees = order.get("cumFeeDetail")
            if not filled.is_finite() or not 0 <= filled <= quantity:
                raise ValueError("invalid fill quantity")
            if filled and not isinstance(fees, dict):
                raise ValueError("missing fee breakdown")
            base_fee = Decimal((fees or {}).get(self.base_coin, "0"))
            if not base_fee.is_finite():
                raise ValueError("invalid fee data")
            self.holdings += (filled if buying else -filled) - base_fee
        except click.ClickException:
            raise
        except Exception:
            log({**entry, "status": "unconfirmed"})
            raise click.ClickException(
                f"Could not confirm demo order {order_link}. Check the demo order history."
            ) from None
        log({
            **entry,
            "status": order["orderStatus"],
            "filled_quantity": str(filled),
            "average_price": order.get("avgPrice"),
            "fees": fees,
            "remaining_base": str(self.holdings),
        })
        if not filled or self.holdings < 0 or (not buying and self.holdings >= step):
            raise click.ClickException("Demo fill differs from the simulation. Reconcile the demo balance.")

    def _final_order(self, session, order_id: str) -> dict:
        for index in range(5):
            response = session.get_open_orders(category="spot", symbol=self.symbol, orderId=order_id)
            if response.get("retCode") != 0:
                raise ValueError("demo order status unavailable")
            for order in response.get("result", {}).get("list", []):
                if order.get("orderId") == order_id and order.get("orderStatus") in _TERMINAL:
                    return order
            if index < 4:
                time.sleep(1)
        raise TimeoutError("demo order did not reach a terminal state")

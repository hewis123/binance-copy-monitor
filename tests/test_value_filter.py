from __future__ import annotations

import tempfile
import unittest
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from yingcapital_monitor.app import _passes_value_filter, run_monitor
from yingcapital_monitor.binance import BinanceOperationsSnapshot, OperationDataUnavailable
from yingcapital_monitor.config import Settings
from yingcapital_monitor.models import parse_orders
from yingcapital_monitor.state import MonitorState, PendingNotification, load_state, save_state


def row(quantity: str, price: str, timestamp: int, *, symbol: str = "BTCUSDT", side: str = "BUY") -> dict:
    return {
        "symbol": symbol, "baseAsset": symbol.removesuffix("USDT"),
        "quoteAsset": "USDT", "side": side, "positionSide": "LONG",
        "type": "MARKET", "executedQty": quantity, "avgPrice": price,
        "totalPnl": "999999", "orderTime": timestamp, "orderUpdateTime": timestamp,
    }


class ValueFilterTests(unittest.TestCase):
    def settings(self, directory: str) -> Settings:
        return Settings("5075281354358777856", "熬鹰资本", "Asia/Shanghai",
                        Path(directory) / "state.json", "fake-token", "fake-chat")

    def snapshot(self, rows: list[dict]) -> BinanceOperationsSnapshot:
        return BinanceOperationsSnapshot({"nickname": "熬鹰资本", "positionShow": False}, rows, len(rows), None)

    def test_strict_threshold_preserves_dedup_for_filtered_trades(self) -> None:
        rows = [row("0.49999999", "100000", 1),
                row("0.5", "100000", 2, side="SELL"),
                row("0.50000001", "100000", 3, side="SELL")]
        with tempfile.TemporaryDirectory() as directory:
            settings = self.settings(directory)
            save_state(settings.state_path, MonitorState(settings.portfolio_id, initialized=True))
            with patch("yingcapital_monitor.app.BinanceClient.fetch_operations", return_value=self.snapshot(rows)), \
                 patch("yingcapital_monitor.app.TelegramNotifier.send_telegram") as send:
                self.assertEqual(run_monitor(settings), 0)
                self.assertEqual(send.call_count, 1)
                self.assertEqual(send.call_args.args[0].executed_qty, Decimal("0.50000001"))
                self.assertEqual(send.call_args.args[0].action, "CLOSE_LONG")
                state = load_state(settings.state_path, settings.portfolio_id)
                self.assertEqual(len(state.seen_order_fingerprints), 3)
                self.assertEqual(state.pending, [])
                self.assertEqual(run_monitor(settings), 0)
                self.assertEqual(send.call_count, 1)

    def test_old_small_pending_is_dropped_and_large_pending_still_retries(self) -> None:
        small, large = [order.to_event() for order in parse_orders([
            row("1", "100", 1), row("1", "50001", 2)])]
        with tempfile.TemporaryDirectory() as directory:
            settings = self.settings(directory)
            save_state(settings.state_path, MonitorState(
                settings.portfolio_id, initialized=True,
                pending=[PendingNotification(small), PendingNotification(large)]))
            with patch("yingcapital_monitor.app.BinanceClient.fetch_operations", side_effect=OperationDataUnavailable("unavailable")), \
                 patch("yingcapital_monitor.app.TelegramNotifier.send_telegram", side_effect=[RuntimeError("temporary"), None]) as send:
                self.assertEqual(run_monitor(settings), 1)
                state = load_state(settings.state_path, settings.portfolio_id)
                self.assertEqual([item.event.event_id for item in state.pending], [large.event_id])
                self.assertEqual(run_monitor(settings), 1)
                self.assertEqual([call.args[0].event_id for call in send.call_args_list], [large.event_id, large.event_id])
                self.assertEqual(load_state(settings.state_path, settings.portfolio_id).pending, [])

    def test_pepe_uses_contract_quantity_without_extra_multiplier(self) -> None:
        small, large = [order.to_event() for order in parse_orders([
            row("13500000", "0.0037", 1, symbol="1000PEPEUSDT"),
            row("13520000", "0.0037", 2, symbol="1000PEPEUSDT")])]
        self.assertFalse(_passes_value_filter(small))
        self.assertTrue(_passes_value_filter(large))

    def test_unknown_or_invalid_value_is_not_sent(self) -> None:
        event = parse_orders([row("1", "50001", 1)])[0].to_event()
        for changes in ({"avg_price": Decimal("NaN")}, {"avg_price": Decimal("Infinity")},
                        {"executed_qty": Decimal("-1")}, {"avg_price": Decimal("0")},
                        {"quote_asset": "BTC"}):
            with self.subTest(changes=changes):
                self.assertFalse(_passes_value_filter(replace(event, **changes)))


if __name__ == "__main__":
    unittest.main()

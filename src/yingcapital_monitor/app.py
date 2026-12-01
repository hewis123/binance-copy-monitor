from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .binance import BinanceClient, BinanceError, OperationDataUnavailable
from .config import Settings
from .models import ACTION_LABELS, TradeEvent, parse_orders
from .notify import TelegramNotifier
from .state import PendingNotification, load_state, save_state


LOGGER = logging.getLogger("yingcapital_monitor")
MAX_SEEN_FINGERPRINTS = 2_000
MIN_TRADE_VALUE_USDT = Decimal("50000")


def _passes_value_filter(event: TradeEvent) -> bool:
    # 按实际成交名义金额筛选；不使用保证金、杠杆或盈亏，等于门槛也过滤。
    if (event.quote_asset or "USDT") != "USDT":
        return False
    quantity, price = event.executed_qty, event.avg_price
    if not quantity.is_finite() or not price.is_finite():
        return False
    if quantity <= 0 or price <= 0:
        return False
    return quantity * price > MIN_TRADE_VALUE_USDT


def _now(timezone_name: str) -> str:
    try:
        selected_timezone = ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError:
        LOGGER.warning("系统缺少时区 %s，时间回退为 UTC", timezone_name)
        selected_timezone = timezone.utc
    return datetime.now(selected_timezone).isoformat(timespec="seconds")


def _deliver_pending(
    state,
    settings: Settings,
    notifier: TelegramNotifier,
) -> list[str]:
    errors: list[str] = []
    eligible = [item for item in state.pending if _passes_value_filter(item.event)]
    filtered_count = len(state.pending) - len(eligible)
    state.pending = eligible
    if filtered_count:
        LOGGER.info(
            "[%s] 成交价值过滤：已过滤 %d 条；仅推送单条成交价值 > %s USDT，"
            "未知金额或非 USDT 计价记录也不推送",
            settings.trader_name,
            filtered_count,
            MIN_TRADE_VALUE_USDT,
        )
    for item in list(state.pending):
        event_id = item.event.event_id
        if not item.delivered["telegram"]:
            try:
                notifier.send_telegram(item.event)
                item.delivered["telegram"] = True
                save_state(settings.state_path, state)
                LOGGER.info(
                    "[%s] Telegram 已发送：action=%s symbol=%s event=%s",
                    settings.trader_name,
                    ACTION_LABELS[item.event.action],
                    item.event.symbol,
                    event_id[:12],
                )
            except Exception as error:
                errors.append(f"Telegram {event_id}: {type(error).__name__}")
                LOGGER.error(
                    "[%s] Telegram 通知失败，将在下次运行重试："
                    "event=%s（详细错误已隐藏）",
                    settings.trader_name,
                    event_id[:12],
                )

    state.pending = [
        item for item in state.pending if not all(item.delivered.values())
    ]
    save_state(settings.state_path, state)
    return errors


def _merge_seen(old: list[str], current: list[str]) -> list[str]:
    merged: list[str] = []
    known: set[str] = set()
    for fingerprint in old + current:
        if fingerprint not in known:
            known.add(fingerprint)
            merged.append(fingerprint)
    return merged[-MAX_SEEN_FINGERPRINTS:]


def run_monitor(settings: Settings) -> int:
    LOGGER.info(
        "[%s] 推送规则：单条成交数量 × 成交价 > %s USDT（严格大于）",
        settings.trader_name,
        MIN_TRADE_VALUE_USDT,
    )
    state = load_state(settings.state_path, settings.portfolio_id)
    notifier = TelegramNotifier(settings)
    delivery_errors = _deliver_pending(state, settings, notifier)

    try:
        snapshot = BinanceClient(settings.portfolio_id).fetch_operations()
    except OperationDataUnavailable as error:
        LOGGER.error(
            "[%s] 最新操作记录当前不可用；保留独立状态，不生成提醒：%s",
            settings.trader_name,
            error,
        )
        return 1
    except BinanceError as error:
        LOGGER.error(
            "[%s] 读取最新操作记录失败；保留独立状态，不生成提醒：%s",
            settings.trader_name,
            error,
        )
        return 1

    actual_name = str(snapshot.detail.get("nickname", "")).strip()
    if actual_name and actual_name != settings.trader_name:
        LOGGER.warning(
            "[%s] 配置显示昵称与币安昵称不同：实际=%s；"
            "项目 ID 已验证，继续使用配置昵称监控",
            settings.trader_name,
            actual_name,
        )

    orders = parse_orders(snapshot.order_rows)
    now = _now(settings.timezone)
    fingerprints = [order.fingerprint for order in orders]
    latest_order = max(
        orders,
        key=lambda order: (order.operation_time, order.order_time),
        default=None,
    )

    if not state.initialized:
        state.initialized = True
        state.initialized_at = now
        state.updated_at = now
        state.last_order_time = latest_order.operation_time if latest_order else None
        state.latest_order_fingerprint = (
            latest_order.fingerprint if latest_order else None
        )
        state.api_index_value = snapshot.index_value
        state.seen_order_fingerprints = _merge_seen([], fingerprints)
        save_state(settings.state_path, state)
        LOGGER.info(
            "[%s] 首次有效运行：已将最新 %d 条操作记录保存为独立基准；"
            "positionShow=%s；不发送旧交易提醒",
            settings.trader_name,
            len(orders),
            snapshot.detail.get("positionShow"),
        )
        return 1 if delivery_errors else 0

    seen = set(state.seen_order_fingerprints)
    new_orders = [order for order in orders if order.fingerprint not in seen]
    new_orders.sort(key=lambda order: (order.operation_time, order.order_time))

    if (
        new_orders
        and len(snapshot.order_rows) >= 100
        and not any(fingerprint in seen for fingerprint in fingerprints)
    ):
        LOGGER.warning(
            "[%s] 最新 100 条记录与旧基准没有交集，期间可能超过接口单页容量；"
            "仍将当前可见记录逐条处理",
            settings.trader_name,
        )

    existing_pending = {item.event.event_id for item in state.pending}
    for order in new_orders:
        event = order.to_event()
        if event.event_id not in existing_pending:
            state.pending.append(PendingNotification(event=event))
            existing_pending.add(event.event_id)

    state.seen_order_fingerprints = _merge_seen(
        state.seen_order_fingerprints, fingerprints
    )
    state.updated_at = now
    state.api_index_value = snapshot.index_value
    if latest_order is not None:
        previous_latest_time = state.last_order_time or 0
        if latest_order.operation_time >= previous_latest_time:
            state.last_order_time = latest_order.operation_time
            state.latest_order_fingerprint = latest_order.fingerprint
    save_state(settings.state_path, state)

    if not new_orders:
        LOGGER.info(
            "[%s] 最新操作记录无新增：读取=%d，接口总数=%d，"
            "positionShow=%s；不发送消息",
            settings.trader_name,
            len(orders),
            snapshot.total,
            snapshot.detail.get("positionShow"),
        )
        return 1 if delivery_errors else 0

    LOGGER.info(
        "[%s] 检测到 %d 条新增真实操作记录，按成交价值门槛筛选后发送 Telegram",
        settings.trader_name,
        len(new_orders),
    )
    new_errors = _deliver_pending(state, settings, notifier)
    return 1 if delivery_errors or new_errors else 0


def run_monitors(settings_list: tuple[Settings, ...]) -> int:
    failures = 0
    for settings in settings_list:
        try:
            failures += 1 if run_monitor(settings) else 0
        except Exception as error:
            failures += 1
            LOGGER.error(
                "[%s] 监控执行失败：%s（不影响其他交易员）",
                settings.trader_name,
                type(error).__name__,
            )
    return 1 if failures else 0


def check_api(settings: Settings) -> int:
    try:
        snapshot = BinanceClient(settings.portfolio_id).fetch_operations()
    except OperationDataUnavailable as error:
        LOGGER.error("[%s] 最新操作记录接口不可用：%s", settings.trader_name, error)
        return 2
    except BinanceError as error:
        LOGGER.error("[%s] 币安接口验证失败：%s", settings.trader_name, error)
        return 1

    orders = parse_orders(snapshot.order_rows)
    LOGGER.info(
        "[%s] 接口验证成功：nickname=%s，portfolioType=%s，"
        "positionShow=%s，接口总数=%d，本页有效成交=%d",
        settings.trader_name,
        snapshot.detail.get("nickname"),
        snapshot.detail.get("portfolioType"),
        snapshot.detail.get("positionShow"),
        snapshot.total,
        len(orders),
    )
    if orders:
        latest = max(orders, key=lambda order: order.operation_time)
        LOGGER.info(
            "[%s] 最新真实记录：action=%s symbol=%s qty=%s price=%s "
            "operationTime=%d orderTime=%d orderUpdateTime=%d",
            settings.trader_name,
            ACTION_LABELS[latest.action or ""],
            latest.symbol,
            latest.executed_qty,
            latest.avg_price,
            latest.operation_time,
            latest.order_time,
            latest.order_update_time,
        )
    else:
        LOGGER.info("[%s] 当前没有公开操作记录；空列表是有效结果", settings.trader_name)
    return 0


def check_apis(settings_list: tuple[Settings, ...]) -> int:
    results = [check_api(settings) for settings in settings_list]
    return 0 if all(result == 0 for result in results) else 1


def send_test(settings: Settings) -> int:
    try:
        TelegramNotifier(settings).send_text(
            "FERS｜监控通知测试\n"
            "这是一条部署测试消息，不代表交易员发生了交易。\n"
            f"监控对象：{settings.trader_name}\n"
            f"项目 ID：{settings.portfolio_id}\n"
            f"时间：{_now(settings.timezone)}\n"
            "收到本消息仅说明 Telegram 通知已连通；"
            "币安数据读取与定时触发需另行验收。"
        )
        LOGGER.info("Telegram 连通性测试通知已发送")
        return 0
    except Exception:
        LOGGER.error("Telegram 连通性测试失败（详细错误已隐藏）")
        return 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="币安交易员公开操作记录监控")
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--check-api",
        action="store_true",
        help="验证所有已启用交易员的最新操作记录接口，不发送通知",
    )
    group.add_argument(
        "--test-notification",
        action="store_true",
        help="仅发送一条 Telegram 连通性测试通知",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    args = build_parser().parse_args(argv)
    try:
        settings_list = Settings.all_from_env(
            require_notifications=not args.check_api
        )
        if args.check_api:
            return check_apis(settings_list)
        if args.test_notification:
            return send_test(settings_list[0])
        return run_monitors(settings_list)
    except Exception as error:
        LOGGER.error("程序执行失败：%s（详细错误已隐藏）", type(error).__name__)
        return 1


if __name__ == "__main__":
    sys.exit(main())


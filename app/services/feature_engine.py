from __future__ import annotations

from datetime import date, datetime
from typing import Any

OUTGOING_TYPES = {"TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY"}
MONEY_OUT_TYPES = OUTGOING_TYPES
WINDOW_FEATURES = {
    "failed_logins": (20, 30, 45, 60),
    "out_count": (10, 15, 20, 25, 30),
    "out_sum": (15, 30, 60, 90),
}


def parse_timestamp(value: str) -> datetime:
    return datetime.fromisoformat(value)


def get_customer_id(event: dict) -> Any:
    return event.get("customer", {}).get("id")


def get_event_time(event: dict) -> datetime:
    return parse_timestamp(event["ts"])


def _same_typed_value(left: Any, right: Any) -> bool:
    return left is not None and right is not None and type(left) is type(right) and left == right


def _same(old: dict, current: dict, path: str) -> bool:
    def get(obj):
        cur: Any = obj
        for part in path.split("."):
            if not isinstance(cur, dict):
                return None
            cur = cur.get(part)
        return cur
    return _same_typed_value(get(old), get(current))


def is_same_customer(old_event: dict, current_event: dict) -> bool:
    return _same(old_event, current_event, "customer.id")


def is_same_account(old_event: dict, current_event: dict) -> bool:
    return _same(old_event, current_event, "account_id")


def is_inside_window(old_event: dict, current_event: dict, minutes: int) -> bool:
    seconds = (get_event_time(current_event) - get_event_time(old_event)).total_seconds()
    return 0 <= seconds <= minutes * 60


def _matches(
    old: dict,
    current: dict,
    *,
    types: set[str] | None = None,
    window: int | None = None,
    key: str | None = None,
    include_current: bool = False,
    predicate=None,
) -> bool:
    if types is not None and old.get("type") not in types:
        return False
    if key and not _same(old, current, key):
        return False
    if window is not None and not is_inside_window(old, current, window):
        return False
    if predicate is not None and not predicate(old):
        return False
    return True


def _events(history: list[dict], current: dict, *, include_current=False):
    # Current event is explicitly added only for features whose specification says so.
    return [*history, current] if include_current else history


def _count(history, current, **kwargs) -> int:
    return sum(1 for old in _events(history, current, include_current=kwargs.pop("include_current", False))
               if _matches(old, current, **kwargs))


def _sum(history, current, **kwargs) -> int:
    return sum(
        old["amount"] for old in _events(history, current, include_current=kwargs.pop("include_current", False))
        if type(old.get("amount")) is int and _matches(old, current, **kwargs)
    )


def _unique_count(history, current, value_path: str, **kwargs) -> int:
    values = []
    for old in _events(history, current, include_current=kwargs.pop("include_current", False)):
        if not _matches(old, current, **kwargs):
            continue
        value: Any = old
        for part in value_path.split("."):
            value = value.get(part) if isinstance(value, dict) else None
        if value is not None and not any(type(value) is type(v) and value == v for v in values):
            values.append(value)
    return len(values)


def _latest(history: list[dict], current: dict, *, types: set[str], key: str):
    candidates = [
        old for old in history
        if old.get("type") in types and _same(old, current, key)
        and get_event_time(old) < get_event_time(current)
    ]
    return max(candidates, key=get_event_time) if candidates else None


def _mins_since(history, current, *, types: set[str], key: str, predicate=None):
    candidates = [
        old for old in history
        if old.get("type") in types and _same(old, current, key)
        and get_event_time(old) < get_event_time(current)
        and (predicate is None or predicate(old))
    ]
    if not candidates:
        return None
    # Whole minutes are rounded down.
    latest_time = get_event_time(max(candidates, key=get_event_time))
    return int((get_event_time(current) - latest_time).total_seconds() // 60)


def _date_in_dhaka(value: str) -> date:
    # Challenge timestamps are Bangladesh time (+06:00); date values are calendar dates.
    return date.fromisoformat(value)


def _calendar_days_since(first_seen: str, current_ts: str) -> int:
    current_date = get_event_time({"ts": current_ts}).date()
    return (current_date - _date_in_dhaka(first_seen)).days


def _feature_values(event: dict, history: list[dict]) -> dict:
    t = event.get("type")
    acct = "account_id"
    cust = "customer.id"
    card = "card_id"
    device = "device_id"
    payee = "counterparty.account_id"
    current_is_out = t in OUTGOING_TYPES
    facts: dict[str, Any] = {}

    # Current-event inclusion is deliberately explicit per the keyword table.
    facts["f.agents_90m"] = _unique_count(
        history, event, "agent_id", types={"MFS_CASHOUT"}, window=90, key=acct,
        include_current=True,
    ) if event.get("account_id") is not None else None

    facts["f.bills_20m"] = _count(history, event, types={"BILL_PAY"}, window=20, key=acct)
    facts["f.card_30m"] = _count(history, event, types={"CARD_TXN"}, window=30, key=card) if event.get("card_id") is not None else None
    facts["f.card_cnt_5m"] = _count(history, event, types={"CARD_TXN"}, window=5, key=card) if event.get("card_id") is not None else None
    facts["f.card_count_10m"] = _count(history, event, types={"CARD_TXN"}, window=10, key=card) if event.get("card_id") is not None else None
    facts["f.card_max_120m"] = max(
        [old["amount"] for old in _events(history, event, include_current=True)
         if type(old.get("amount")) is int and _matches(old, event, types={"CARD_TXN"}, window=120, key=card)],
        default=None,
    ) if event.get("card_id") is not None else None
    facts["f.card_max_30m"] = max(
        [old["amount"] for old in history
         if type(old.get("amount")) is int and _matches(old, event, types={"CARD_TXN"}, window=30, key=card)],
        default=None,
    ) if event.get("card_id") is not None else None
    facts["f.card_txn_15m"] = _count(history, event, types={"CARD_TXN"}, window=15, key=card) if event.get("card_id") is not None else None
    facts["f.cash_count_60m"] = _count(history, event, types={"MFS_CASHOUT"}, window=60, key=cust)
    facts["f.cash_max_45m"] = max(
        [old["amount"] for old in history
         if type(old.get("amount")) is int and _matches(old, event, types={"MFS_CASHOUT"}, window=45, key=acct)],
        default=None,
    ) if event.get("account_id") is not None else None
    facts["f.cashouts_10m"] = _count(history, event, types={"MFS_CASHOUT"}, window=10, key=acct)
    facts["f.cp_senders_30m"] = _unique_count(
        history, event, acct, types={"TRANSFER"}, window=30, key=payee, include_current=True,
    ) if t == "TRANSFER" else None
    facts["f.cust_amt_60m"] = _sum(history, event, types={"TRANSFER", "LOGIN"}, window=60, key=cust)
    facts["f.dev_big_60m"] = _count(
        history, event, types={"TRANSFER", "MFS_CASHOUT"}, window=60, key=device,
        predicate=lambda old: type(old.get("amount")) is int and old["amount"] >= 10000,
    )
    facts["f.dev_fail_30m"] = _count(
        history, event, types={"LOGIN"}, window=30, key=device,
        predicate=lambda old: old.get("success") is False,
    )
    facts["f.dev_people_60m"] = _unique_count(
        history, event, cust, types={"LOGIN", "TRANSFER"}, window=60, key=device,
    )
    facts["f.devices_60m"] = _unique_count(
        history, event, device, types={"LOGIN"}, window=60, key=cust,
    )
    facts["f.failed_25m"] = _count(
        history, event, types={"LOGIN"}, window=25, key=cust,
        predicate=lambda old: old.get("success") is False,
    )
    for n in WINDOW_FEATURES["failed_logins"]:
        facts[f"f.failed_logins_{n}m"] = _count(
            history, event, types={"LOGIN"}, window=n, key=cust,
            predicate=lambda old: old.get("success") is False,
        )

    last_transfer = _latest(history, event, types={"TRANSFER"}, key=acct)
    last_out = _latest(history, event, types={"TRANSFER", "MFS_CASHOUT"}, key=acct)
    last_reset = _latest(history, event, types={"PASSWORD_RESET"}, key=cust)
    last_device = _latest(history, event, types={"DEVICE_CHANGE"}, key=cust)
    facts["f.last_memo"] = last_transfer.get("memo") if last_transfer else None
    facts["f.last_out_memo"] = last_out.get("memo") if last_out else None
    facts["f.last_reset_method"] = last_reset.get("method") if last_reset else None
    facts["f.mins_since_device_change"] = _mins_since(history, event, types={"DEVICE_CHANGE"}, key=cust)
    facts["f.mins_since_fail"] = _mins_since(
        history, event, types={"LOGIN"}, key=cust,
        predicate=lambda old: old.get("success") is False,
    )
    facts["f.mins_since_login"] = _mins_since(
        history, event, types={"LOGIN"}, key=cust,
        predicate=lambda old: old.get("success") is True,
    )
    facts["f.mins_since_out"] = _mins_since(history, event, types=OUTGOING_TYPES, key=acct)
    facts["f.mins_since_reset"] = _mins_since(history, event, types={"PASSWORD_RESET"}, key=cust)
    facts["f.mins_since_sim_swap"] = _mins_since(history, event, types={"SIM_SWAP"}, key=cust)
    facts["f.new_device"] = last_device.get("new_device_id") if last_device else None

    facts["f.out_cnt_60m"] = _count(history, event, types=OUTGOING_TYPES, window=60, key=acct)
    for n in WINDOW_FEATURES["out_count"]:
        facts[f"f.out_count_{n}m"] = _count(history, event, types=OUTGOING_TYPES, window=n, key=acct)
    facts["f.out_new_sum_90m"] = _sum(
        history, event, types={"TRANSFER"}, window=90, key=acct,
        predicate=lambda old: old.get("counterparty", {}).get("first_seen") is None,
    )
    facts["f.out_sum_30m_inc"] = _sum(
        history, event, types=OUTGOING_TYPES, window=30, key=acct, include_current=True,
    )
    for n in WINDOW_FEATURES["out_sum"]:
        facts[f"f.out_sum_{n}m"] = _sum(history, event, types=OUTGOING_TYPES, window=n, key=acct)
    facts["f.payers_60m"] = _unique_count(history, event, acct, types={"TRANSFER"}, window=60, key=payee)
    facts["f.senders_15m"] = _unique_count(
        history, event, acct, types={"TRANSFER"}, window=15, key=payee, include_current=True,
    )
    facts["f.senders_to_cp_60m"] = _unique_count(
        history, event, acct, types={"TRANSFER"}, window=60, key=payee, include_current=True,
    )
    facts["f.small_card_10m"] = _count(
        history, event, types={"CARD_TXN"}, window=10, key=card,
        predicate=lambda old: type(old.get("amount")) is int and old["amount"] <= 100,
    ) if event.get("card_id") is not None else None
    facts["f.tr_max_60m"] = max(
        [old["amount"] for old in history
         if type(old.get("amount")) is int and _matches(old, event, types={"TRANSFER"}, window=60, key=acct)],
        default=None,
    ) if event.get("account_id") is not None else None

    return facts


def build_facts(event: dict, history: list[dict]) -> dict:
    """Return all built-in facts and all features defined by the contest keyword table."""
    facts = _feature_values(event, history)
    if "amount" in event and event.get("amount") is not None:
        facts["event.amount"] = event["amount"]
    t = event.get("type")
    customer = event.get("customer") or {}

    # Built-in facts are only present for the event categories specified.
    if t in MONEY_OUT_TYPES:
        facts["txn.hour"] = get_event_time(event).hour
        facts["account.balance"] = None  # Set by processor using live available balance.
        if "geo" in event and "home_geo" in customer:
            facts["txn.geo_is_home"] = event["geo"] == customer["home_geo"]
        else:
            facts["txn.geo_is_home"] = None
        if "amount" in event and "avg_monthly_out" in customer:
            facts["txn.amount_pct_of_monthly_avg"] = (
                event["amount"] * 100 // max(1, customer["avg_monthly_out"])
            )
        else:
            facts["txn.amount_pct_of_monthly_avg"] = None

    if t == "TRANSFER":
        cp = event.get("counterparty") or {}
        first_seen = cp.get("first_seen")
        facts["counterparty.is_new"] = first_seen is None
        facts["counterparty.first_seen_days"] = (
            _calendar_days_since(first_seen, event["ts"]) if first_seen is not None else None
        )
        # Processor supplies confirmed-fraud state and beneficiary-add recency.
        facts["counterparty.confirmed_fraud"] = None
        facts["counterparty.mins_since_beneficiary_add"] = None

    return facts


# Backward-compatible helpers used by earlier tests.
def calculate_failed_logins_45m(event: dict, history: list[dict]) -> int:
    return _count(history, event, types={"LOGIN"}, window=45, key="customer.id",
                  predicate=lambda old: old.get("success") is False)


def calculate_mins_since_sim_swap(event: dict, history: list[dict]) -> int | None:
    return _mins_since(history, event, types={"SIM_SWAP"}, key="customer.id")


def calculate_out_count_10m(event: dict, history: list[dict]) -> int:
    return _count(history, event, types=OUTGOING_TYPES, window=10, key="account_id")

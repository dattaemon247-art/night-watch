from datetime import datetime
from zoneinfo import ZoneInfo
from typing import Any

from app.services.feature_engine import build_facts
from app.services.rule_compiler import compile_ruleset, RuleCompilationError
from app.services.rule_engine import evaluate_ruleset

MONEY_IN = {"SALARY_CREDIT", "REMITTANCE_IN"}
MONEY_OUT = {"TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY"}
NON_MONEY = {
    "LOGIN", "DEVICE_CHANGE", "SIM_SWAP", "PASSWORD_RESET",
    "BENEFICIARY_ADD", "RULES_UPDATE", "SESSION_START", "SESSION_END",
}


def ack_response():
    return {
        "decision": "ACK",
        "reason_codes": ["NONE"],
        "matched_rules": [],
        "actions": [],
    }


def flatten_event(event: dict, prefix="event") -> dict:
    result = {}
    for key, value in event.items():
        path = f"{prefix}.{key}"
        if isinstance(value, dict):
            result.update(flatten_event(value, path))
        elif value is not None:
            result[path] = value
    return result


def collect_rule_facts(condition: dict) -> set[str]:
    result = set()
    if "fact" in condition:
        result.add(condition["fact"])
    for group in ("all", "any"):
        for child in condition.get(group, []):
            result.update(collect_rule_facts(child))
    if "not" in condition:
        result.update(collect_rule_facts(condition["not"]))
    return result


def get_evaluation_facts(state, event: dict, account: dict) -> dict:
    facts = build_facts(event, state.history)
    facts.update(flatten_event(event))
    if event.get("type") in MONEY_OUT:
        facts["account.balance"] = account["balance"]

    if event.get("type") == "TRANSFER":
        counterparty = event.get("counterparty", {})
        payee_id = counterparty.get("account_id")
        facts["counterparty.confirmed_fraud"] = payee_id in state.confirmed_fraud_payees

        beneficiary_events = [
            old for old in state.history
            if old.get("type") == "BENEFICIARY_ADD"
            and old.get("customer", {}).get("id") == event.get("customer", {}).get("id")
            and old.get("beneficiary", {}).get("account_id") == payee_id
            and datetime.fromisoformat(old["ts"]) < datetime.fromisoformat(event["ts"])
        ]
        if beneficiary_events:
            latest = max(beneficiary_events, key=lambda old: datetime.fromisoformat(old["ts"]))
            facts["counterparty.mins_since_beneficiary_add"] = int(
                (datetime.fromisoformat(event["ts"]) - datetime.fromisoformat(latest["ts"])).total_seconds() // 60
            )

    return facts


def facts_used_by_rules(compiled_ruleset: dict) -> list[str]:
    # Preserve first-read order: explanations follow the ordered rules and the
    # left-to-right condition tree, while repeated facts appear only once.
    names = []
    seen = set()

    def visit(condition):
        if "fact" in condition:
            name = condition["fact"]
            if not name.startswith("event.") and name not in seen:
                seen.add(name)
                names.append(name)
            return
        for group in ("all", "any"):
            for child in condition.get(group, []):
                visit(child)
        if "not" in condition:
            visit(condition["not"])

    for rule in compiled_ruleset["rules"]:
        visit(rule["when"])
    return names


def make_explanation(decision, reason_codes, matched_rules, facts):
    reason = reason_codes[0] if reason_codes else "NONE"
    source = f" by {', '.join(matched_rules)}" if matched_rules else ""

    def display(value):
        if value is True:
            return "true"
        if value is False:
            return "false"
        if value is None:
            return "null"
        return str(value)

    # Keep the first-read order established by facts_used_by_rules.
    fact_text = ", ".join(f"{key}={display(value)}" for key, value in facts.items())
    return f"{decision}{source} ({reason}); facts: {fact_text}." if fact_text else f"{decision}{source} ({reason})."


def process_analyst_verdict(state, event: dict) -> dict:
    ref_seq = event.get("ref_seq")
    verdict = event.get("verdict")
    original = state.payloads.get(ref_seq)

    if original and original.get("type") == "TRANSFER":
        payee_id = original.get("counterparty", {}).get("account_id")
        if verdict == "FRAUD" and payee_id:
            state.confirmed_fraud_payees.add(payee_id)

    hold = state.holds.get(ref_seq)
    if hold is None or hold["resolved"]:
        return ack_response()

    sender = state.accounts[hold["account_id"]]
    amount = hold["amount"]

    if verdict == "FRAUD":
        sender["balance"] += amount
        sender["reserved"] -= amount
    elif verdict == "LEGIT":
        sender["reserved"] -= amount
        if hold["event_type"] == "TRANSFER" and hold.get("rail") == "INTERNAL":
            recipient = state.accounts.get(hold.get("payee_account_id"))
            if recipient is not None:
                recipient["balance"] += amount

    hold["resolved"] = True
    return ack_response()


def process_event(state, event: dict[str, Any]) -> dict:
    event_type = event.get("type")

    if event_type == "ANALYST_VERDICT":
        return process_analyst_verdict(state, event)
    if event_type in NON_MONEY:
        return ack_response()
    if event_type not in MONEY_IN | MONEY_OUT:
        return ack_response()

    account_id = event.get("account_id")
    account = state.accounts.get(account_id)
    if account is None:
        return {"__http_error__": "UNKNOWN_ACCOUNT"}

    amount = event.get("amount")
    if type(amount) is not int or amount <= 0:
        return {"__http_error__": "INVALID_FIELD"}

    if event_type in MONEY_IN:
        account["balance"] += amount
        return {
            "decision": "APPROVE",
            "reason_codes": ["NONE"],
            "matched_rules": [],
            "actions": [],
            "balance_after": account["balance"],
            "explanation": f"APPROVE; incoming funds of {amount} credited.",
        }

    if account["frozen"]:
        return {
            "decision": "DECLINE",
            "reason_codes": ["ACCOUNT_FROZEN"],
            "matched_rules": [],
            "actions": [],
            "balance_after": account["balance"],
            "explanation": "DECLINE because the account is frozen.",
        }

    if account["balance"] < amount:
        return {
            "decision": "DECLINE",
            "reason_codes": ["INSUFFICIENT_FUNDS"],
            "matched_rules": [],
            "actions": [],
            "balance_after": account["balance"],
            "explanation": "DECLINE because available funds are insufficient.",
        }

    try:
        compiled = compile_ruleset(state.rules)
    except (RuleCompilationError, KeyError, TypeError):
        return {"__http_error__": "COMPILATION_FAILED", "__status_code__": 422}

    all_facts = get_evaluation_facts(state, event, account)
    result = evaluate_ruleset(compiled, all_facts)
    decision = result["decision"]
    reason_codes = result["reason_codes"]
    matched_rules = result["matched_rules"]

    used_names = facts_used_by_rules(compiled)
    response_facts = {name: all_facts.get(name) for name in used_names}
    actions = []

    # Capacity is partitioned by the Dhaka wall-clock hour, regardless of
    # the UTC offset used in the incoming timestamp.
    event_time = datetime.fromisoformat(event["ts"])
    hour_key = event_time.astimezone(ZoneInfo("Asia/Dhaka")).strftime("%Y-%m-%dT%H")
    if decision == "HOLD":
        used = state.hold_counts.get(hour_key, 0)
        capacity = state.config.get("hold_capacity_per_hour", 0)
        if used >= capacity:
            decision = "APPROVE"
            reason_codes = ["HOLD_CAPACITY_EXCEEDED"]
        else:
            state.hold_counts[hour_key] = used + 1

    if decision == "DECLINE" and result.get("freeze", False):
        account["frozen"] = True
        actions.append({"type": "FREEZE", "account_id": account_id})

    if decision == "APPROVE":
        account["balance"] -= amount
        if event_type == "TRANSFER" and event.get("rail") == "INTERNAL":
            recipient_id = event.get("counterparty", {}).get("account_id")
            recipient = state.accounts.get(recipient_id)
            if recipient is None:
                return {"__http_error__": "UNKNOWN_ACCOUNT"}
            recipient["balance"] += amount

    elif decision == "HOLD":
        account["balance"] -= amount
        account["reserved"] += amount
        state.holds[event["seq"]] = {
            "account_id": account_id,
            "amount": amount,
            "event_type": event_type,
            "rail": event.get("rail"),
            "payee_account_id": event.get("counterparty", {}).get("account_id"),
            "resolved": False,
        }

    return {
        "decision": decision,
        "reason_codes": reason_codes,
        "matched_rules": matched_rules,
        "actions": actions,
        "balance_after": account["balance"],
        "facts": response_facts,
        "explanation": make_explanation(
            decision, reason_codes, matched_rules, response_facts
        ),
    }

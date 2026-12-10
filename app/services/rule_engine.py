from __future__ import annotations
import unicodedata
from typing import Any


def _strict_equal(left: Any, right: Any) -> bool:
    return type(left) is type(right) and left == right


def compare_fact(fact_value: Any, op: str, expected: Any) -> bool:
    if op == "is_missing":
        return fact_value is None
    if fact_value is None:
        return False

    if op in ("eq", "neq"):
        equal = _strict_equal(fact_value, expected)
        return equal if op == "eq" else not equal

    if op in ("gt", "gte", "lt", "lte"):
        if type(fact_value) not in (int, float) or type(expected) not in (int, float):
            return False
        return {
            "gt": fact_value > expected,
            "gte": fact_value >= expected,
            "lt": fact_value < expected,
            "lte": fact_value <= expected,
        }[op]

    if op in ("in", "not_in"):
        if not isinstance(expected, list):
            return False
        found = any(_strict_equal(fact_value, item) for item in expected)
        return found if op == "in" else not found

    if op == "contains_any":
        if not isinstance(fact_value, str) or not isinstance(expected, list):
            return False
        source = unicodedata.normalize("NFC", fact_value).casefold()
        return any(
            isinstance(item, str)
            and unicodedata.normalize("NFC", item).casefold() in source
            for item in expected
        )
    return False


def evaluate_condition(condition: dict[str, Any], facts: dict[str, Any]) -> bool:
    if "fact" in condition:
        return compare_fact(
            facts.get(condition["fact"]),
            condition.get("op", ""),
            condition.get("value"),
        )
    if "all" in condition:
        return all(evaluate_condition(child, facts) for child in condition["all"])
    if "any" in condition:
        return any(evaluate_condition(child, facts) for child in condition["any"])
    if "not" in condition:
        return not evaluate_condition(condition["not"], facts)
    return False


def evaluate_ruleset(compiled_ruleset: dict[str, Any], facts: dict[str, Any]) -> dict[str, Any]:
    decision = compiled_ruleset["default"]["decision"]
    reason = compiled_ruleset["default"]["reason"]
    matched = []
    freeze = False

    for rule in compiled_ruleset["rules"]:
        if evaluate_condition(rule["when"], facts):
            matched.append(rule["id"])
            decision = rule["then"]["decision"]
            reason = rule["then"]["reason"]
            if decision == "DECLINE" and rule["then"].get("freeze", False):
                freeze = True
            if rule.get("stop", False):
                break

    return {
        "decision": decision,
        "reason_codes": [reason],
        "matched_rules": matched,
        "freeze": freeze,
    }

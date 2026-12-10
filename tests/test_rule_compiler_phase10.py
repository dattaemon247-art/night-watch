import pytest

from app.services.rule_compiler import compile_rule, compile_ruleset, RuleCompilationError
from app.services.rule_engine import evaluate_ruleset, compare_fact


def rule(text, rid="R1"):
    return {"id": rid, "priority": 1, "enabled": True, "text": text}


def test_outcome_first_and_condition_first_equivalent():
    a = compile_rule(rule('If the customer has failed to log in 2 or more times in the 45 minutes before this event, hold it for the analysts as an account takeover, and keep checking the rest.'))
    b = compile_rule(rule('Hold it for the analysts as an account takeover when the customer has failed to log in 2 or more times in the 45 minutes before this event, and keep checking the rest.'))
    assert a["when"] == b["when"]
    assert a["then"] == b["then"]
    assert a["stop"] is False


def test_nested_all_any_grouping_from_night_zero():
    text = ("If the customer's SIM was swapped 60 minutes ago or less, and it's a transfer to a payee "
            "they have never paid before, and on top of both of those either the amount is 50000 Taka "
            "or more or the account has already sent 1 or more outgoing payments (transfers, MFS cash-outs, "
            "card payments or bill payments) in the 10 minutes before this one, then decline it as an "
            "account takeover, freeze the account, and don't check any further rules.")
    c = compile_rule(rule(text))
    assert c["when"]["all"][0] == {"fact": "f.mins_since_sim_swap", "op": "lte", "value": 60}
    assert c["when"]["all"][1] == {"fact": "counterparty.is_new", "op": "eq", "value": True}
    assert c["when"]["all"][2]["any"][0] == {"fact": "event.amount", "op": "gte", "value": 50000}
    assert c["when"]["all"][2]["any"][1] == {"fact": "f.out_count_10m", "op": "gte", "value": 1}
    assert c["then"] == {"decision": "DECLINE", "reason": "ACCOUNT_TAKEOVER", "freeze": True}
    assert c["stop"] is True


def test_not_condition_and_empty_groups_engine_semantics():
    compiled = {"default": {"decision": "APPROVE", "reason": "NONE"}, "rules": [
        {"id": "N", "when": {"not": {"fact": "event.memo", "op": "is_missing"}},
         "then": {"decision": "HOLD", "reason": "CARD_TESTING", "freeze": False}, "stop": True}
    ]}
    assert evaluate_ruleset(compiled, {"event.memo": "hello"})["decision"] == "HOLD"
    assert evaluate_ruleset(compiled, {})["decision"] == "APPROVE"
    assert compare_fact(None, "not_in", ["x"]) is False


def test_disabled_rules_are_skipped_and_priority_sorted():
    text = 'If the customer has failed to log in 2 or more times in the 45 minutes before this event, hold it for the analysts as an account takeover, and keep checking the rest.'
    rs = {"version": "v", "default": {"decision": "APPROVE", "reason": "NONE"}, "rules": [
        rule(text, "z"),
        {"id": "disabled", "priority": 0, "enabled": False, "text": "not a valid rule"},
        {**rule(text, "a"), "priority": 1},
    ]}
    c = compile_ruleset(rs)
    assert [x["id"] for x in c["rules"]] == ["a", "z"]


def test_unsupported_ambiguous_rule_fails_closed():
    with pytest.raises(RuleCompilationError):
        compile_rule(rule('If the customer has a mysterious risk score of 90 or more, decline it as mule activity, and keep checking the rest.'))


def test_rule_must_say_one_decision_reason_and_stop():
    with pytest.raises(RuleCompilationError):
        compile_rule(rule('If the customer has failed to log in 2 or more times in the 45 minutes before this event, decline it as mule activity.'))

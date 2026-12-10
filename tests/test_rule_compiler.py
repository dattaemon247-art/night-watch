from app.services.rule_compiler import compile_ruleset
from app.services.rule_engine import evaluate_ruleset, compare_fact


RULE2 = "Decline it as an account takeover and freeze the account when three things come together: the customer's latest SIM swap was 60 minutes ago or less, it's a transfer to a payee this customer has never paid before, and either the amount is at least 50000 Taka or this account already made at least 1 outgoing payment (a transfer, MFS cash-out, card payment or bill payment) in the 10 minutes before this one. Once that matches, don't check any further rules."
RULE3 = "If the customer has failed to log in 2 or more times in the 45 minutes before this event, and their SIM was swapped 60 minutes ago or less, hold it for the analysts as an account takeover, and keep checking the rest."


def test_night0_rule_texts_compile_and_evaluate():
    ruleset = {
        "version": "R-2", "default": {"decision": "APPROVE", "reason": "NONE"},
        "rules": [
            {"id": "R-ATO-02", "priority": 10, "enabled": True, "text": RULE2},
            {"id": "R-ATO-03", "priority": 20, "enabled": True, "text": RULE3},
        ],
    }
    compiled = compile_ruleset(ruleset)
    facts = {
        "f.mins_since_sim_swap": 15, "counterparty.is_new": True,
        "event.amount": 15000, "f.out_count_10m": 0, "f.failed_logins_45m": 2,
    }
    result = evaluate_ruleset(compiled, facts)
    assert result["decision"] == "HOLD"
    assert result["reason_codes"] == ["ACCOUNT_TAKEOVER"]
    assert result["matched_rules"] == ["R-ATO-03"]
    assert result["freeze"] is False


def test_rule_order():
    rs = {"default": {"decision": "APPROVE", "reason": "NONE"}, "rules": [
        {"id": "R-ATO-03", "priority": 20, "enabled": True, "text": RULE3},
        {"id": "R-ATO-02", "priority": 10, "enabled": True, "text": RULE2},
    ]}
    compiled = compile_ruleset(rs)
    assert [r["id"] for r in compiled["rules"]] == ["R-ATO-02", "R-ATO-03"]


def test_strict_boolean_number_comparison():
    assert compare_fact(True, "eq", 1) is False
    assert compare_fact(None, "neq", 1) is False
    assert compare_fact(None, "is_missing", None) is True

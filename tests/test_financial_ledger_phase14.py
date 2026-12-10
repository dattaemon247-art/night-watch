from types import SimpleNamespace

from app.services.processor import process_event


def make_state(*, decision="HOLD", capacity=10, balance=1000):
    return SimpleNamespace(
        accounts={
            "A-1": {"customer_id": "C-1", "balance": balance, "reserved": 0, "frozen": False},
            "A-2": {"customer_id": "C-2", "balance": 200, "reserved": 0, "frozen": False},
        },
        payloads={}, holds={}, confirmed_fraud_payees=set(), history=[],
        hold_counts={}, config={"hold_capacity_per_hour": capacity},
        rules={"version": "R1", "default": {"decision": decision, "reason": "DEFAULT"}, "rules": []},
    )


def transfer(seq=2, ts="2026-12-10T10:00:00+06:00", amount=100, rail="NPSB"):
    return {
        "type": "TRANSFER", "seq": seq, "ts": ts, "account_id": "A-1", "amount": amount,
        "rail": rail, "customer": {"id": "C-1"},
        "counterparty": {"account_id": "A-2", "bank": "BANK", "name": "Payee", "first_seen": None},
    }


def test_approve_debits_sender_and_credits_internal_recipient():
    state = make_state(decision="APPROVE")
    result = process_event(state, transfer(rail="INTERNAL"))
    assert result["decision"] == "APPROVE"
    assert result["balance_after"] == 900
    assert state.accounts["A-2"]["balance"] == 300


def test_hold_reserves_available_balance_without_crediting_internal_recipient():
    state = make_state()
    result = process_event(state, transfer(rail="INTERNAL"))
    assert result["decision"] == "HOLD"
    assert result["balance_after"] == 900
    assert state.accounts["A-1"]["reserved"] == 100
    assert state.accounts["A-2"]["balance"] == 200
    assert state.holds[2]["resolved"] is False


def test_decline_does_not_change_balance():
    state = make_state(decision="DECLINE")
    result = process_event(state, transfer())
    assert result["decision"] == "DECLINE"
    assert result["balance_after"] == 1000
    assert state.accounts["A-1"]["reserved"] == 0


def test_fraud_verdict_releases_hold_and_marks_transfer_payee():
    state = make_state()
    process_event(state, transfer(rail="INTERNAL"))
    state.payloads[2] = transfer(rail="INTERNAL")
    result = process_event(state, {"type": "ANALYST_VERDICT", "ref_seq": 2, "verdict": "FRAUD"})
    assert result["decision"] == "ACK"
    assert state.accounts["A-1"]["balance"] == 1000
    assert state.accounts["A-1"]["reserved"] == 0
    assert "A-2" in state.confirmed_fraud_payees


def test_legit_verdict_captures_hold_and_credits_internal_recipient():
    state = make_state()
    event = transfer(rail="INTERNAL")
    process_event(state, event)
    state.payloads[2] = event
    process_event(state, {"type": "ANALYST_VERDICT", "ref_seq": 2, "verdict": "LEGIT"})
    assert state.accounts["A-1"]["balance"] == 900
    assert state.accounts["A-1"]["reserved"] == 0
    assert state.accounts["A-2"]["balance"] == 300


def test_fraud_verdict_for_non_hold_has_no_money_effect_but_marks_payee():
    state = make_state(decision="APPROVE")
    event = transfer()
    process_event(state, event)
    state.payloads[2] = event
    before = state.accounts["A-1"]["balance"]
    process_event(state, {"type": "ANALYST_VERDICT", "ref_seq": 2, "verdict": "FRAUD"})
    assert state.accounts["A-1"]["balance"] == before
    assert "A-2" in state.confirmed_fraud_payees


def test_hold_capacity_is_dhaka_hour_not_timestamp_offset_hour():
    state = make_state(capacity=1)
    # 04:00 UTC is 10:00 in Dhaka; these represent the same Dhaka hour.
    first = transfer(2, "2026-12-10T04:10:00+00:00")
    second = transfer(3, "2026-12-10T10:20:00+06:00")
    assert process_event(state, first)["decision"] == "HOLD"
    second_result = process_event(state, second)
    assert second_result["decision"] == "APPROVE"
    assert second_result["reason_codes"] == ["HOLD_CAPACITY_EXCEEDED"]
    assert state.hold_counts == {"2026-12-10T10": 1}


def test_resolving_hold_does_not_restore_hourly_capacity():
    state = make_state(capacity=1)
    first = transfer(2)
    process_event(state, first)
    state.payloads[2] = first
    process_event(state, {"type": "ANALYST_VERDICT", "ref_seq": 2, "verdict": "FRAUD"})
    second = process_event(state, transfer(3, "2026-12-10T10:30:00+06:00"))
    assert second["decision"] == "APPROVE"
    assert second["reason_codes"] == ["HOLD_CAPACITY_EXCEEDED"]


def test_frozen_account_still_receives_incoming_credit():
    state = make_state()
    state.accounts["A-1"]["frozen"] = True
    event = {"type": "SALARY_CREDIT", "account_id": "A-1", "amount": 250}
    result = process_event(state, event)
    assert result["decision"] == "APPROVE"
    assert result["balance_after"] == 1250


def test_frozen_account_declines_later_money_out_without_debit():
    state = make_state()
    state.accounts["A-1"]["frozen"] = True
    result = process_event(state, transfer())
    assert result["decision"] == "DECLINE"
    assert result["reason_codes"] == ["ACCOUNT_FROZEN"]
    assert result["balance_after"] == 1000

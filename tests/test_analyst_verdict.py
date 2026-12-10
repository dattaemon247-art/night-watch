from types import SimpleNamespace
from app.services.processor import process_event


def make_state():
    return SimpleNamespace(
        accounts={
            "A-1": {"balance": 85000, "reserved": 15000, "frozen": False},
            "A-2": {"balance": 20000, "reserved": 0, "frozen": False},
        },
        payloads={6: {
            "type": "TRANSFER", "account_id": "A-1", "amount": 15000,
            "rail": "INTERNAL", "counterparty": {"account_id": "A-2"},
        }},
        holds={6: {
            "account_id": "A-1", "amount": 15000, "event_type": "TRANSFER",
            "rail": "INTERNAL", "payee_account_id": "A-2", "resolved": False,
        }},
        confirmed_fraud_payees=set(),
    )


def test_fraud_verdict_releases_money():
    state = make_state()
    result = process_event(state, {"type": "ANALYST_VERDICT", "ref_seq": 6, "verdict": "FRAUD"})
    assert result["decision"] == "ACK"
    assert state.accounts["A-1"]["balance"] == 100000
    assert state.accounts["A-1"]["reserved"] == 0
    assert state.holds[6]["resolved"] is True
    assert "A-2" in state.confirmed_fraud_payees


def test_legit_internal_transfer_credits_recipient():
    state = make_state()
    result = process_event(state, {"type": "ANALYST_VERDICT", "ref_seq": 6, "verdict": "LEGIT"})
    assert result["decision"] == "ACK"
    assert state.accounts["A-1"]["balance"] == 85000
    assert state.accounts["A-1"]["reserved"] == 0
    assert state.accounts["A-2"]["balance"] == 35000
    assert state.holds[6]["resolved"] is True


def test_repeated_verdict_has_no_extra_money_effect():
    state = make_state()
    fraud = {"type": "ANALYST_VERDICT", "ref_seq": 6, "verdict": "FRAUD"}
    process_event(state, fraud)
    process_event(state, fraud)
    assert state.accounts["A-1"]["balance"] == 100000
    assert state.accounts["A-1"]["reserved"] == 0

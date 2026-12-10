from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)


def make_start(sid, rules=None):
    return {
        "session_id": sid, "seq": 1, "type": "SESSION_START",
        "ts": "2026-12-10T22:30:00+06:00",
        "received_at": "2026-12-10T22:30:00+06:00",
        "config": {
            "night_start": "2026-12-10T22:30:00+06:00",
            "night_end": "2026-12-11T04:00:00+06:00",
            "gap_timeout_ms": 100, "hold_capacity_per_hour": 2,
            "accounts": [{"account_id": "A-1", "customer_id": "C-1", "balance": 1000}],
            "rules": rules or {"version": "R1", "default": {"decision": "APPROVE", "reason": "NONE"}, "rules": []},
        },
    }


def test_missing_field_is_400_and_does_not_take_seq():
    sid = "P8-MISSING"
    assert client.post("/decide", json=make_start(sid)).status_code == 200

    bad = {
        "session_id": sid, "seq": 2, "type": "LOGIN",
        "ts": "2026-12-10T22:31:00+06:00",
        "received_at": "2026-12-10T22:31:00+06:00",
        "customer": {"id": "C-1"},
    }
    response = client.post("/decide", json=bad)
    assert response.status_code == 400
    assert response.json() == {"error": "MISSING_FIELD"}

    # Same seq can be used by a corrected event.
    good = {
        **bad,
        "customer": {
            "id": "C-1", "segment": "GENERAL", "age_band": "26-35",
            "account_age_days": 100, "last_active_days": 1,
            "avg_monthly_out": 1000, "home_geo": "Dhaka",
        },
        "device_id": "D-1", "geo": "Dhaka", "success": True,
    }
    ok = client.post("/decide", json=good)
    assert ok.status_code == 200
    assert ok.json()["decision"] == "ACK"


def test_unknown_internal_recipient_is_400():
    sid = "P8-UNKNOWN-RECIPIENT"
    client.post("/decide", json=make_start(sid))
    event = {
        "session_id": sid, "seq": 2, "type": "TRANSFER",
        "ts": "2026-12-10T22:31:00+06:00",
        "received_at": "2026-12-10T22:31:00+06:00",
        "customer": {
            "id": "C-1", "segment": "GENERAL", "age_band": "26-35",
            "account_age_days": 100, "last_active_days": 1,
            "avg_monthly_out": 1000, "home_geo": "Dhaka",
        },
        "account_id": "A-1", "amount": 100, "rail": "INTERNAL",
        "device_id": "D-1", "geo": "Dhaka",
        "counterparty": {
            "account_id": "A-404", "bank": "Byte City",
            "name": "Unknown", "first_seen": None,
        },
    }
    response = client.post("/decide", json=event)
    assert response.status_code == 400
    assert response.json() == {"error": "UNKNOWN_ACCOUNT"}


def test_failed_start_compilation_returns_422_but_creates_session():
    sid = "P8-START-422"
    bad_rules = {
        "version": "bad", "default": {"decision": "APPROVE", "reason": "NONE"},
        "rules": [{"id": "BAD", "priority": 1, "enabled": True, "text": "This English rule is not supported"}],
    }
    start = make_start(sid, bad_rules)
    first = client.post("/decide", json=start)
    assert first.status_code == 422
    assert first.json() == {"error": "COMPILATION_FAILED"}

    duplicate = client.post("/decide", json=start)
    assert duplicate.status_code == 422
    assert duplicate.json() == {"error": "COMPILATION_FAILED"}

    # The session exists and a non-money event still receives ACK.
    login = {
        "session_id": sid, "seq": 2, "type": "LOGIN",
        "ts": "2026-12-10T22:31:00+06:00",
        "received_at": "2026-12-10T22:31:00+06:00",
        "customer": {
            "id": "C-1", "segment": "GENERAL", "age_band": "26-35",
            "account_age_days": 100, "last_active_days": 1,
            "avg_monthly_out": 1000, "home_geo": "Dhaka",
        },
        "device_id": "D-1", "geo": "Dhaka", "success": True,
    }
    assert client.post("/decide", json=login).json()["decision"] == "ACK"


def test_invalid_amount_does_not_consume_sequence():
    sid = "P8-AMOUNT"
    client.post("/decide", json=make_start(sid))
    customer = {
        "id": "C-1", "segment": "GENERAL", "age_band": "26-35",
        "account_age_days": 100, "last_active_days": 1,
        "avg_monthly_out": 1000, "home_geo": "Dhaka",
    }
    event = {
        "session_id": sid, "seq": 2, "type": "SALARY_CREDIT",
        "ts": "2026-12-10T22:31:00+06:00",
        "received_at": "2026-12-10T22:31:00+06:00",
        "customer": customer, "account_id": "A-1",
        "amount": 0, "source": "Employer",
    }
    bad = client.post("/decide", json=event)
    assert bad.status_code == 400
    assert bad.json() == {"error": "INVALID_FIELD"}

    event["amount"] = 500
    good = client.post("/decide", json=event)
    assert good.status_code == 200
    assert good.json()["balance_after"] == 1500

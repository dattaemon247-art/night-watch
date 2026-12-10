from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)


def start(sid):
    return {
        "session_id": sid, "seq": 1, "type": "SESSION_START",
        "ts": "2026-12-10T22:30:00+06:00",
        "received_at": "2026-12-10T22:30:00+06:00",
        "config": {
            "night_start": "2026-12-10T22:30:00+06:00",
            "night_end": "2026-12-11T04:00:00+06:00",
            "gap_timeout_ms": 100, "hold_capacity_per_hour": 2,
            "accounts": [{"account_id": "A-1", "customer_id": "C-1", "balance": 1000}],
            "rules": {"version": "R1", "default": {"decision": "APPROVE", "reason": "NONE"}, "rules": []},
        },
    }


def base(sid, seq, kind, minute):
    return {
        "session_id": sid, "seq": seq, "type": kind,
        "ts": f"2026-12-10T22:{minute:02d}:00+06:00",
        "received_at": f"2026-12-10T22:{minute:02d}:00+06:00",
    }


def test_malformed_json_returns_exact_error():
    response = client.post("/decide", content=b'{"session_id":')
    assert response.status_code == 400
    assert response.json() == {"error": "MALFORMED_JSON"}


def test_invalid_analyst_verdict_type_is_400_and_does_not_consume_seq():
    sid = "P15-VERDICT-TYPE"
    assert client.post("/decide", json=start(sid)).status_code == 200
    bad = {**base(sid, 2, "ANALYST_VERDICT", 31), "ref_seq": 1, "verdict": []}
    response = client.post("/decide", json=bad)
    assert response.status_code == 400
    assert response.json() == {"error": "INVALID_FIELD"}

    good = {**bad, "verdict": "FRAUD"}
    corrected = client.post("/decide", json=good)
    assert corrected.status_code == 200
    assert corrected.json()["decision"] == "ACK"


def test_invalid_rules_update_is_rejected_without_consuming_sequence():
    sid = "P15-RULES-VALIDATION"
    assert client.post("/decide", json=start(sid)).status_code == 200
    bad = {**base(sid, 2, "RULES_UPDATE", 31), "rules": []}
    response = client.post("/decide", json=bad)
    assert response.status_code == 400
    assert response.json() == {"error": "INVALID_FIELD"}

    valid_rules = {
        "version": "R2",
        "default": {"decision": "APPROVE", "reason": "NONE"},
        "rules": [],
    }
    good = {**bad, "rules": valid_rules}
    corrected = client.post("/decide", json=good)
    assert corrected.status_code == 200
    assert corrected.json()["decision"] == "ACK"


def test_session_end_is_idempotent_and_later_sequence_is_stale():
    sid = "P15-END"
    assert client.post("/decide", json=start(sid)).status_code == 200
    end = base(sid, 2, "SESSION_END", 31)
    first = client.post("/decide", json=end)
    assert first.status_code == 200
    assert first.json()["decision"] == "ACK"

    duplicate = client.post("/decide", json=end)
    assert duplicate.status_code == 200
    assert duplicate.json() == first.json()

    later = base(sid, 3, "SESSION_END", 32)
    stale = client.post("/decide", json=later)
    assert stale.status_code == 409
    assert stale.json() == {"error": "STALE_SEQ"}


def test_failed_rules_update_compilation_consumes_seq_but_keeps_previous_rules():
    sid = "P15-RULES-422"
    assert client.post("/decide", json=start(sid)).status_code == 200
    bad_rules = {
        "version": "R2",
        "default": {"decision": "APPROVE", "reason": "NONE"},
        "rules": [{"id": "BAD", "priority": 1, "enabled": True,
                   "text": "This text is deliberately not a supported rule."}],
    }
    update = {**base(sid, 2, "RULES_UPDATE", 31), "rules": bad_rules}
    failed = client.post("/decide", json=update)
    assert failed.status_code == 422
    assert failed.json() == {"error": "COMPILATION_FAILED"}

    duplicate = client.post("/decide", json=update)
    assert duplicate.status_code == 422
    assert duplicate.json() == failed.json()

    # The failed update consumed seq 2, so seq 3 can proceed.
    login = {
        **base(sid, 3, "LOGIN", 32),
        "customer": {
            "id": "C-1", "segment": "GENERAL", "age_band": "26-35",
            "account_age_days": 100, "last_active_days": 1,
            "avg_monthly_out": 1000, "home_geo": "Dhaka",
        },
        "device_id": "D-1", "geo": "Dhaka", "success": True,
    }
    assert client.post("/decide", json=login).json()["decision"] == "ACK"

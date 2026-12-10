from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)


def start_event():
    return {
        "session_id": "TEST-1", "seq": 1, "type": "SESSION_START",
        "ts": "2026-12-10T22:30:00+06:00",
        "received_at": "2026-12-10T22:30:00+06:00",
        "config": {
            "night_start": "2026-12-10T22:30:00+06:00",
            "night_end": "2026-12-11T04:00:00+06:00",
            "gap_timeout_ms": 1500, "hold_capacity_per_hour": 5,
            "accounts": [{"account_id": "A-1", "customer_id": "C-1", "balance": 1000}],
            "rules": {"version": "R-1", "default": {"decision": "APPROVE", "reason": "NONE"}, "rules": []}
        }
    }


def test_session_start_and_ack_event():
    assert client.post("/decide", json=start_event()).json()["decision"] == "ACK"
    event = {
        "session_id": "TEST-1", "seq": 2, "type": "LOGIN",
        "ts": "2026-12-10T22:31:00+06:00", "received_at": "2026-12-10T22:31:00+06:00",
        "customer": {
            "id": "C-1", "segment": "GENERAL", "age_band": "26-35",
            "account_age_days": 100, "last_active_days": 1,
            "avg_monthly_out": 1000, "home_geo": "Dhaka",
        }, "device_id": "D-1", "geo": "Dhaka", "success": True
    }
    first = client.post("/decide", json=event)
    duplicate = client.post("/decide", json=event)
    assert first.status_code == 200
    assert first.json() == duplicate.json()
    assert first.json()["decision"] == "ACK"


def test_unknown_session():
    event = {
        "session_id": "MISSING", "seq": 2, "type": "LOGIN",
        "ts": "2026-12-10T22:31:00+06:00", "received_at": "2026-12-10T22:31:00+06:00"
    }
    response = client.post("/decide", json=event)
    assert response.status_code == 400
    assert response.json() == {"error": "UNKNOWN_SESSION"}

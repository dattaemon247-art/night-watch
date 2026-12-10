from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)


def test_night0_transfer_hold():
    sid = "NIGHT0-INTEGRATION"
    start = {
        "session_id": sid, "seq": 1, "type": "SESSION_START",
        "ts": "2026-12-10T22:30:00+06:00", "received_at": "2026-12-10T22:30:00+06:00",
        "config": {
            "night_start": "2026-12-10T22:30:00+06:00",
            "night_end": "2026-12-11T04:00:00+06:00",
            "hold_capacity_per_hour": 5, "gap_timeout_ms": 1500,
            "accounts": [{"account_id": "A-113", "customer_id": "C-113", "balance": 80000}],
            "rules": {"version": "R-1", "default": {"decision": "APPROVE", "reason": "NONE"}, "rules": []},
        },
    }
    assert client.post("/decide", json=start).json()["decision"] == "ACK"

    customer = {
        "id": "C-113", "segment": "SALARIED", "age_band": "26-35",
        "avg_monthly_out": 30000, "home_geo": "Rajshahi",
        "account_age_days": 1460, "last_active_days": 1,
    }
    events = [
        {"seq": 2, "type": "LOGIN", "ts": "2026-12-10T22:40:00+06:00",
         "customer": customer, "device_id": "D-ff02", "geo": "Dhaka", "success": False},
        {"seq": 3, "type": "LOGIN", "ts": "2026-12-10T23:03:00+06:00",
         "customer": customer, "device_id": "D-ff02", "geo": "Dhaka", "success": False},
        {"seq": 4, "type": "SIM_SWAP", "ts": "2026-12-10T23:05:00+06:00", "customer": customer},
    ]
    for item in events:
        payload = {"session_id": sid, "received_at": item["ts"], **item}
        response = client.post("/decide", json=payload)
        assert response.status_code == 200
        assert response.json()["decision"] == "ACK"

    update = {
        "session_id": sid, "seq": 5, "type": "RULES_UPDATE",
        "ts": "2026-12-10T23:10:00+06:00", "received_at": "2026-12-10T23:10:00+06:00",
        "rules": {
            "version": "R-2", "default": {"decision": "APPROVE", "reason": "NONE"},
            "rules": [
                {"id": "R-ATO-02", "priority": 10, "enabled": True,
                 "text": "If the customer's SIM was swapped 60 minutes ago or less, and it's a transfer to a payee they have never paid before, and on top of both of those either the amount is 50000 Taka or more or the account has already sent 1 or more outgoing payments (transfers, MFS cash-outs, card payments or bill payments) in the 10 minutes before this one, then decline it as an account takeover, freeze the account, and don't check any further rules."},
                {"id": "R-ATO-03", "priority": 20, "enabled": True,
                 "text": "If the customer has failed to log in 2 or more times in the 45 minutes before this event, and their SIM was swapped 60 minutes ago or less, hold it for the analysts as an account takeover, and keep checking the rest."},
            ],
        },
    }
    assert client.post("/decide", json=update).json()["decision"] == "ACK"

    transfer = {
        "session_id": sid, "seq": 6, "type": "TRANSFER",
        "ts": "2026-12-10T23:20:00+06:00", "received_at": "2026-12-10T23:20:03+06:00",
        "customer": customer, "account_id": "A-113", "rail": "NPSB",
        "device_id": "D-ff02", "geo": "Dhaka",
        "counterparty": {"account_id": "X-771", "bank": "Eastern Bank",
                         "name": "Rakib Traders", "first_seen": None},
        "amount": 15000, "memo": "invest bonus",
    }
    response = client.post("/decide", json=transfer)
    assert response.status_code == 200
    body = response.json()
    assert body["decision"] == "HOLD"
    assert body["reason_codes"] == ["ACCOUNT_TAKEOVER"]
    assert body["matched_rules"] == ["R-ATO-03"]
    assert body["balance_after"] == 65000
    assert body["facts"] == {
        "counterparty.is_new": True, "f.failed_logins_45m": 2,
        "f.mins_since_sim_swap": 15, "f.out_count_10m": 0,
    }

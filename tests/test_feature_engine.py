from app.services.feature_engine import build_facts


def make_event(seq, event_type, timestamp, customer_id="C-113", **extra):
    event = {
        "session_id": "TEST-FEATURE", "seq": seq, "type": event_type,
        "ts": timestamp, "received_at": timestamp, "customer": {"id": customer_id},
    }
    event.update(extra)
    return event


def test_night0_features():
    history = [
        make_event(2, "LOGIN", "2026-12-10T22:40:00+06:00", success=False),
        make_event(3, "LOGIN", "2026-12-10T23:03:00+06:00", success=False),
        make_event(4, "SIM_SWAP", "2026-12-10T23:05:00+06:00"),
    ]
    transfer = make_event(
        6, "TRANSFER", "2026-12-10T23:20:00+06:00",
        account_id="A-113", amount=15000,
        counterparty={"account_id": "X-771", "first_seen": None},
    )
    facts = build_facts(transfer, history)
    assert facts["event.amount"] == 15000
    assert facts["counterparty.is_new"] is True
    assert facts["f.mins_since_sim_swap"] == 15
    assert facts["f.out_count_10m"] == 0
    assert facts["f.failed_logins_45m"] == 2


def test_outgoing_payment_count():
    history = [
        make_event(2, "TRANSFER", "2026-12-10T23:12:00+06:00", account_id="A-113"),
        make_event(3, "BILL_PAY", "2026-12-10T23:14:00+06:00", account_id="A-113"),
        make_event(4, "TRANSFER", "2026-12-10T23:15:00+06:00", account_id="A-999"),
    ]
    current = make_event(
        5, "TRANSFER", "2026-12-10T23:20:00+06:00",
        account_id="A-113", amount=1000, counterparty={"first_seen": None},
    )
    assert build_facts(current, history)["f.out_count_10m"] == 2


def test_failed_login_customer_filter():
    history = [
        make_event(2, "LOGIN", "2026-12-10T23:00:00+06:00", customer_id="C-113", success=False),
        make_event(3, "LOGIN", "2026-12-10T23:01:00+06:00", customer_id="C-999", success=False),
        make_event(4, "LOGIN", "2026-12-10T23:02:00+06:00", customer_id="C-113", success=True),
    ]
    current = make_event(
        5, "TRANSFER", "2026-12-10T23:10:00+06:00",
        customer_id="C-113", account_id="A-113", amount=1000,
        counterparty={"first_seen": None},
    )
    assert build_facts(current, history)["f.failed_logins_45m"] == 1

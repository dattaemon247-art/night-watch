from app.services.feature_engine import build_facts


def ev(seq, kind, ts, **kwargs):
    return {"seq": seq, "type": kind, "ts": ts, **kwargs}


def test_full_feature_table_and_current_event_inclusion():
    customer = {"id": "C1"}
    old_transfer = ev(
        2, "TRANSFER", "2026-12-10T10:00:00+06:00",
        customer=customer, account_id="A1", amount=250,
        counterparty={"account_id": "P1", "first_seen": None},
    )
    current = ev(
        3, "TRANSFER", "2026-12-10T10:10:00+06:00",
        customer=customer, account_id="A1", amount=500,
        counterparty={"account_id": "P1", "first_seen": None},
    )
    facts = build_facts(current, [old_transfer])
    assert facts["f.out_count_10m"] == 1
    assert facts["f.out_sum_30m_inc"] == 750
    assert facts["f.out_sum_30m"] == 250
    assert facts["f.senders_15m"] == 1
    assert facts["f.senders_to_cp_60m"] == 1
    assert facts["f.payers_60m"] == 1
    assert facts["counterparty.is_new"] is True
    assert facts["counterparty.first_seen_days"] is None


def test_card_features_exclude_current_except_max_120m():
    customer = {"id": "C1"}
    old = ev(2, "CARD_TXN", "2026-12-10T10:00:00+06:00",
             customer=customer, account_id="A1", card_id="CARD1", amount=40)
    current = ev(3, "CARD_TXN", "2026-12-10T10:05:01+06:00",
                 customer=customer, account_id="A1", card_id="CARD1", amount=80)
    facts = build_facts(current, [old])
    assert facts["f.card_30m"] == 1
    assert facts["f.card_cnt_5m"] == 0
    assert facts["f.card_max_120m"] == 80
    assert facts["f.card_max_30m"] == 40
    assert facts["f.small_card_10m"] == 1


def test_failed_login_and_minutes_since_features():
    customer = {"id": "C1"}
    history = [
        ev(2, "LOGIN", "2026-12-10T10:00:00+06:00", customer=customer,
           device_id="D1", success=False),
        ev(3, "SIM_SWAP", "2026-12-10T10:05:00+06:00", customer=customer),
        ev(4, "PASSWORD_RESET", "2026-12-10T10:06:00+06:00", customer=customer,
           method="SMS_OTP"),
        ev(5, "DEVICE_CHANGE", "2026-12-10T10:07:00+06:00", customer=customer,
           new_device_id="D2"),
    ]
    current = ev(6, "LOGIN", "2026-12-10T10:20:00+06:00", customer=customer,
                 device_id="D2", success=True)
    facts = build_facts(current, history)
    assert facts["f.failed_logins_20m"] == 1
    assert facts["f.mins_since_fail"] == 20
    assert facts["f.mins_since_sim_swap"] == 15
    assert facts["f.mins_since_reset"] == 14
    assert facts["f.mins_since_device_change"] == 13
    assert facts["f.last_reset_method"] == "SMS_OTP"
    assert facts["f.new_device"] == "D2"

from app.services.feature_engine import build_facts


def event(seq, kind, minute, **fields):
    return {
        "seq": seq,
        "type": kind,
        "ts": f"2026-12-10T10:{minute:02d}:00+06:00",
        **fields,
    }


def test_exact_window_boundaries_for_failed_logins_and_outgoing_activity():
    customer = {"id": "C1"}
    history = [
        {"type": "LOGIN", "ts": "2026-12-10T09:15:00+06:00", "customer": customer, "success": False},
        {"type": "LOGIN", "ts": "2026-12-10T09:14:59+06:00", "customer": customer, "success": False},
        {"type": "TRANSFER", "ts": "2026-12-10T09:30:00+06:00", "customer": customer,
         "account_id": "A1", "amount": 100},
        {"type": "TRANSFER", "ts": "2026-12-10T09:29:59+06:00", "customer": customer,
         "account_id": "A1", "amount": 200},
    ]
    current = {"type": "TRANSFER", "ts": "2026-12-10T10:00:00+06:00", "customer": customer,
               "account_id": "A1", "amount": 300}
    facts = build_facts(current, history)
    assert facts["f.failed_logins_45m"] == 1
    assert facts["f.out_count_30m"] == 1
    assert facts["f.out_sum_30m"] == 100


def test_current_event_is_included_only_for_explicitly_inclusive_features():
    current = {
        "type": "MFS_CASHOUT", "ts": "2026-12-10T10:30:00+06:00",
        "customer": {"id": "C1"}, "account_id": "A1", "amount": 500,
        "agent_id": "AG1",
    }
    facts = build_facts(current, [])
    assert facts["f.agents_90m"] == 1
    assert facts["f.cash_count_60m"] == 0
    assert facts["f.cashouts_10m"] == 0
    assert facts["f.out_cnt_60m"] == 0
    assert facts["f.out_sum_30m_inc"] == 500
    assert facts["f.out_sum_30m"] == 0


def test_transfer_payee_sender_features_count_current_only_where_specified():
    old = {
        "type": "TRANSFER", "ts": "2026-12-10T10:00:00+06:00",
        "account_id": "A1", "counterparty": {"account_id": "P1"},
    }
    current = {
        "type": "TRANSFER", "ts": "2026-12-10T10:10:00+06:00",
        "account_id": "A2", "counterparty": {"account_id": "P1"},
    }
    facts = build_facts(current, [old])
    assert facts["f.cp_senders_30m"] == 2
    assert facts["f.payers_60m"] == 1
    assert facts["f.senders_15m"] == 2
    assert facts["f.senders_to_cp_60m"] == 2


def test_latest_event_without_optional_value_does_not_fall_back_to_older_value():
    history = [
        {"type": "TRANSFER", "ts": "2026-12-10T10:00:00+06:00", "account_id": "A1", "memo": "older"},
        {"type": "TRANSFER", "ts": "2026-12-10T10:05:00+06:00", "account_id": "A1"},
        {"type": "PASSWORD_RESET", "ts": "2026-12-10T10:00:00+06:00",
         "customer": {"id": "C1"}, "method": "SMS_OTP"},
        {"type": "PASSWORD_RESET", "ts": "2026-12-10T10:06:00+06:00", "customer": {"id": "C1"}},
        {"type": "DEVICE_CHANGE", "ts": "2026-12-10T10:00:00+06:00",
         "customer": {"id": "C1"}, "new_device_id": "D-OLD"},
        {"type": "DEVICE_CHANGE", "ts": "2026-12-10T10:07:00+06:00", "customer": {"id": "C1"}},
    ]
    current = {"type": "TRANSFER", "ts": "2026-12-10T10:10:00+06:00",
               "customer": {"id": "C1"}, "account_id": "A1", "amount": 100}
    facts = build_facts(current, history)
    assert facts["f.last_memo"] is None
    assert facts["f.last_reset_method"] is None
    assert facts["f.new_device"] is None


def test_unique_values_are_type_sensitive_and_features_are_customer_account_scoped():
    history = [
        {"type": "MFS_CASHOUT", "ts": "2026-12-10T10:00:00+06:00",
         "account_id": "A1", "agent_id": 7, "customer": {"id": "C1"}},
        {"type": "MFS_CASHOUT", "ts": "2026-12-10T10:01:00+06:00",
         "account_id": "A1", "agent_id": "7", "customer": {"id": "C1"}},
        {"type": "TRANSFER", "ts": "2026-12-10T10:02:00+06:00",
         "account_id": "A-OTHER", "amount": 999, "customer": {"id": "C1"}},
    ]
    current = {"type": "MFS_CASHOUT", "ts": "2026-12-10T10:03:00+06:00",
               "account_id": "A1", "agent_id": 7, "amount": 10, "customer": {"id": "C1"}}
    facts = build_facts(current, history)
    assert facts["f.agents_90m"] == 2
    assert facts["f.out_sum_30m"] == 0
    assert facts["f.out_sum_30m_inc"] == 10


def test_missing_card_and_account_identifiers_produce_missing_for_identifier_features():
    current = {"type": "CARD_TXN", "ts": "2026-12-10T10:10:00+06:00", "amount": 100}
    facts = build_facts(current, [])
    assert facts["f.card_30m"] is None
    assert facts["f.card_max_120m"] is None
    assert facts["f.card_max_30m"] is None
    assert facts["f.tr_max_60m"] is None


def test_keyword_table_feature_inventory_is_complete():
    current = {
        "type": "TRANSFER", "ts": "2026-12-10T10:30:00+06:00",
        "customer": {"id": "C1"}, "account_id": "A1", "amount": 100,
        "counterparty": {"account_id": "P1", "first_seen": None},
    }
    facts = build_facts(current, [])
    expected = {
        "f.agents_90m", "f.bills_20m", "f.card_30m", "f.card_cnt_5m",
        "f.card_count_10m", "f.card_max_120m", "f.card_max_30m", "f.card_txn_15m",
        "f.cash_count_60m", "f.cash_max_45m", "f.cashouts_10m", "f.cp_senders_30m",
        "f.cust_amt_60m", "f.dev_big_60m", "f.dev_fail_30m", "f.dev_people_60m",
        "f.devices_60m", "f.failed_25m", "f.failed_logins_20m", "f.failed_logins_30m",
        "f.failed_logins_45m", "f.failed_logins_60m", "f.last_memo", "f.last_out_memo",
        "f.last_reset_method", "f.mins_since_device_change", "f.mins_since_fail",
        "f.mins_since_login", "f.mins_since_out", "f.mins_since_reset",
        "f.mins_since_sim_swap", "f.new_device", "f.out_cnt_60m", "f.out_count_10m",
        "f.out_count_15m", "f.out_count_20m", "f.out_count_25m", "f.out_count_30m",
        "f.out_new_sum_90m", "f.out_sum_30m_inc", "f.out_sum_15m", "f.out_sum_30m",
        "f.out_sum_60m", "f.out_sum_90m", "f.payers_60m", "f.senders_15m",
        "f.senders_to_cp_60m", "f.small_card_10m", "f.tr_max_60m",
    }
    assert expected.issubset(facts.keys())


def test_new_payee_transfer_sum_counts_missing_or_null_first_seen_only():
    history = [
        {"type": "TRANSFER", "ts": "2026-12-10T10:00:00+06:00", "account_id": "A1",
         "amount": 100, "counterparty": {"account_id": "P1"}},
        {"type": "TRANSFER", "ts": "2026-12-10T10:01:00+06:00", "account_id": "A1",
         "amount": 200, "counterparty": {"account_id": "P2", "first_seen": None}},
        {"type": "TRANSFER", "ts": "2026-12-10T10:02:00+06:00", "account_id": "A1",
         "amount": 300, "counterparty": {"account_id": "P3", "first_seen": "2026-01-01"}},
        {"type": "MFS_CASHOUT", "ts": "2026-12-10T10:03:00+06:00", "account_id": "A1",
         "amount": 400},
    ]
    current = {"type": "TRANSFER", "ts": "2026-12-10T10:10:00+06:00", "account_id": "A1",
               "amount": 500, "counterparty": {"account_id": "P4", "first_seen": None}}
    facts = build_facts(current, history)
    assert facts["f.out_new_sum_90m"] == 300


def test_recency_features_use_latest_earlier_matching_event_and_floor_minutes():
    history = [
        {"type": "LOGIN", "ts": "2026-12-10T10:00:00+06:00", "customer": {"id": "C1"},
         "success": False},
        {"type": "LOGIN", "ts": "2026-12-10T10:08:59+06:00", "customer": {"id": "C1"},
         "success": False},
        {"type": "LOGIN", "ts": "2026-12-10T10:09:30+06:00", "customer": {"id": "C1"},
         "success": True},
        {"type": "LOGIN", "ts": "2026-12-10T10:09:00+06:00", "customer": {"id": "C2"},
         "success": False},
    ]
    current = {"type": "TRANSFER", "ts": "2026-12-10T10:10:00+06:00", "customer": {"id": "C1"},
               "account_id": "A1", "amount": 100}
    facts = build_facts(current, history)
    assert facts["f.mins_since_fail"] == 1
    assert facts["f.mins_since_login"] == 0

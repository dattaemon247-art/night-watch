
import copy
import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)
FIXTURE = Path(__file__).parent / "fixtures" / "night_0_p03.json"


def _send(event):
    return client.post("/decide", json=event)


def test_exact_night0_reference_with_out_of_order_wave():
    reference = json.loads(FIXTURE.read_text())
    deliveries = {item["event"]["seq"]: item for item in reference["deliveries"]}
    session_id = "PHASE11-NIGHT0-REFERENCE"

    # Use the actual contest payloads, changing only the session ID to isolate the test.
    events = {}
    for seq, delivery in deliveries.items():
        event = copy.deepcopy(delivery["event"])
        event["session_id"] = session_id
        events[seq] = event

    # SESSION_START and LOGIN seq 2 arrive in order.
    for seq in (1, 2):
        response = _send(events[seq])
        assert response.status_code == deliveries[seq]["status"]
        assert response.json() == deliveries[seq]["body"]

    # Contest wave delivers seq 4 before seq 3. The later request must fill the gap
    # before the configured 1500 ms timeout, allowing both to process in seq order.
    with ThreadPoolExecutor(max_workers=2) as pool:
        future_4 = pool.submit(_send, events[4])
        time.sleep(0.05)
        future_3 = pool.submit(_send, events[3])
        response_3 = future_3.result(timeout=3)
        response_4 = future_4.result(timeout=3)

    assert response_3.status_code == deliveries[3]["status"]
    assert response_3.json() == deliveries[3]["body"]
    assert response_4.status_code == deliveries[4]["status"]
    assert response_4.json() == deliveries[4]["body"]

    # RULES_UPDATE, transfer decision, and session close must match the fixture exactly.
    for seq in (5, 6, 7):
        response = _send(events[seq])
        assert response.status_code == deliveries[seq]["status"]
        assert response.json() == deliveries[seq]["body"]


def test_night0_ruleset_update_compiles_both_ato_rules():
    reference = json.loads(FIXTURE.read_text())
    update = next(x["event"] for x in reference["deliveries"]
                  if x["event"]["type"] == "RULES_UPDATE")
    from app.services.rule_compiler import compile_ruleset

    compiled = compile_ruleset(update["rules"])
    by_id = {rule["id"]: rule for rule in compiled["rules"]}

    assert by_id["R-ATO-02"]["when"] == {
        "all": [
            {"fact": "f.mins_since_sim_swap", "op": "lte", "value": 60},
            {"fact": "counterparty.is_new", "op": "eq", "value": True},
            {"any": [
                {"fact": "event.amount", "op": "gte", "value": 50000},
                {"fact": "f.out_count_10m", "op": "gte", "value": 1},
            ]},
        ]
    }
    assert by_id["R-ATO-03"]["when"] == {
        "all": [
            {"fact": "f.failed_logins_45m", "op": "gte", "value": 2},
            {"fact": "f.mins_since_sim_swap", "op": "lte", "value": 60},
        ]
    }
    assert by_id["R-ATO-03"]["then"] == {
        "decision": "HOLD", "reason": "ACCOUNT_TAKEOVER", "freeze": False
    }
    assert by_id["R-ATO-03"]["stop"] is False

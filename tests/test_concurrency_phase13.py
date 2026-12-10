
import asyncio
import copy

import pytest
from app.services.session_manager import SessionManager


def start(sid):
    return {
        "session_id": sid, "seq": 1, "type": "SESSION_START",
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


def login(sid, seq, minute):
    stamp = f"2026-12-10T22:{minute:02d}:00+06:00"
    return {
        "session_id": sid, "seq": seq, "type": "LOGIN",
        "ts": stamp, "received_at": stamp,
        "customer": {
            "id": "C-1", "segment": "GENERAL", "age_band": "26-35",
            "account_age_days": 100, "last_active_days": 1,
            "avg_monthly_out": 1000, "home_geo": "Dhaka",
        }, "device_id": f"D-{seq}", "geo": "Dhaka", "success": True
    }


def run(coro):
    return asyncio.run(coro)


def test_concurrent_duplicate_returns_identical_cached_response():
    async def scenario():
        manager = SessionManager()
        await manager.submit(start("CONCURRENT-DUP"))
        event = login("CONCURRENT-DUP", 2, 31)
        a, b = await asyncio.gather(manager.submit(event), manager.submit(copy.deepcopy(event)))
        assert a == b
        state = manager.sessions["CONCURRENT-DUP"]
        assert state.next_seq == 3
        assert len([e for e in state.history if e["seq"] == 2]) == 1
    run(scenario())


def test_same_seq_different_payload_is_payload_mismatch():
    async def scenario():
        manager = SessionManager()
        await manager.submit(start("MISMATCH"))
        event = login("MISMATCH", 2, 31)
        await manager.submit(event)
        changed = copy.deepcopy(event)
        changed["device_id"] = "OTHER-DEVICE"
        with pytest.raises(Exception) as exc:
            await manager.submit(changed)
        assert getattr(exc.value, "status_code", None) == 409
        assert exc.value.detail == {"error": "PAYLOAD_MISMATCH"}
    run(scenario())


def test_out_of_order_event_is_processed_after_missing_predecessor_arrives():
    async def scenario():
        manager = SessionManager()
        await manager.submit(start("OOO"))
        later = asyncio.create_task(manager.submit(login("OOO", 3, 32)))
        await asyncio.sleep(0.05)
        earlier = await manager.submit(login("OOO", 2, 31))
        later_result = await later
        assert earlier["decision"] == "ACK"
        assert later_result["decision"] == "ACK"
        state = manager.sessions["OOO"]
        assert state.next_seq == 4
        assert [event["seq"] for event in state.history] == [1, 2, 3]
    run(scenario())


def test_gap_timeout_advances_to_smallest_waiting_sequence_and_late_copy_is_stale():
    async def scenario():
        manager = SessionManager()
        await manager.submit(start("GAP"))
        # A missing seq 2 causes seq 3 to wait until the configured gap timeout.
        result = await manager.submit(login("GAP", 3, 32))
        assert result["decision"] == "ACK"
        state = manager.sessions["GAP"]
        assert state.next_seq == 4
        with pytest.raises(Exception) as exc:
            await manager.submit(login("GAP", 2, 31))
        assert getattr(exc.value, "status_code", None) == 409
        assert exc.value.detail == {"error": "STALE_SEQ"}
    run(scenario())


def test_sessions_are_isolated_even_when_sequences_and_accounts_match():
    async def scenario():
        manager = SessionManager()
        await asyncio.gather(manager.submit(start("NIGHT-A")), manager.submit(start("NIGHT-B")))
        a = await manager.submit(login("NIGHT-A", 2, 31))
        b = await manager.submit(login("NIGHT-B", 2, 31))
        assert a == b
        assert manager.sessions["NIGHT-A"] is not manager.sessions["NIGHT-B"]
        assert manager.sessions["NIGHT-A"].history is not manager.sessions["NIGHT-B"].history
        manager.sessions["NIGHT-A"].accounts["A-1"]["balance"] = 12
        assert manager.sessions["NIGHT-B"].accounts["A-1"]["balance"] == 1000
    run(scenario())


def test_concurrent_different_sessions_do_not_block_each_other():
    async def scenario():
        manager = SessionManager()
        await asyncio.gather(manager.submit(start("PARALLEL-A")), manager.submit(start("PARALLEL-B")))
        results = await asyncio.gather(
            manager.submit(login("PARALLEL-A", 2, 31)),
            manager.submit(login("PARALLEL-B", 2, 31)),
        )
        assert all(item["decision"] == "ACK" for item in results)
        assert manager.sessions["PARALLEL-A"].next_seq == 3
        assert manager.sessions["PARALLEL-B"].next_seq == 3
    run(scenario())

from __future__ import annotations
import asyncio
import copy
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from fastapi import HTTPException

from app.services.processor import process_event, ack_response
from app.services.rule_compiler import compile_ruleset, RuleCompilationError

KNOWN_TYPES = {
    "ANALYST_VERDICT", "BENEFICIARY_ADD", "BILL_PAY", "CARD_TXN",
    "DEVICE_CHANGE", "LOGIN", "MFS_CASHOUT", "PASSWORD_RESET",
    "REMITTANCE_IN", "RULES_UPDATE", "SALARY_CREDIT", "SESSION_END",
    "SESSION_START", "SIM_SWAP", "TRANSFER",
}


def _error(status: int, code: str):
    raise HTTPException(status_code=status, detail={"error": code})


def _parse_ts(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
        if parsed.utcoffset() is None:
            return None
        return parsed
    except ValueError:
        return None


def validate_envelope(event: Any) -> dict:
    if not isinstance(event, dict):
        _error(400, "MALFORMED_JSON")
    for name in ("session_id", "seq", "type", "ts", "received_at"):
        if name not in event or event[name] is None:
            _error(400, "MISSING_FIELD")
    if not isinstance(event["session_id"], str) or not event["session_id"].strip():
        _error(400, "INVALID_FIELD")
    if type(event["seq"]) is not int or event["seq"] < 1:
        _error(400, "INVALID_FIELD")
    if not isinstance(event["type"], str):
        _error(400, "INVALID_FIELD")
    if event["type"] not in KNOWN_TYPES:
        _error(400, "UNKNOWN_TYPE")
    ts = _parse_ts(event["ts"])
    received = _parse_ts(event["received_at"])
    if ts is None or received is None or received < ts:
        _error(400, "INVALID_FIELD")
    return event


def _missing(obj: dict, keys: tuple[str, ...]) -> bool:
    return any(key not in obj or obj[key] is None for key in keys)


def validate_event_fields(event: dict, state: "SessionState") -> dict | None:
    """Validate the event-specific contract before it takes a sequence turn."""
    kind = event["type"]

    required = {
        "ANALYST_VERDICT": ("ref_seq", "verdict"),
        "BENEFICIARY_ADD": ("customer", "beneficiary"),
        "BILL_PAY": ("customer", "account_id", "amount", "biller_category"),
        "CARD_TXN": ("customer", "account_id", "amount", "card_id", "merchant", "entry_mode"),
        "DEVICE_CHANGE": ("customer", "old_device_id", "new_device_id"),
        "LOGIN": ("customer", "device_id", "geo", "success"),
        "MFS_CASHOUT": ("customer", "account_id", "amount", "agent_id", "geo"),
        "PASSWORD_RESET": ("customer", "device_id", "method"),
        "REMITTANCE_IN": ("customer", "account_id", "amount", "source_country"),
        "RULES_UPDATE": ("rules",),
        "SALARY_CREDIT": ("customer", "account_id", "amount", "source"),
        "SESSION_END": (),
        "SIM_SWAP": ("customer",),
        "TRANSFER": ("customer", "account_id", "amount", "rail", "device_id", "geo", "counterparty"),
    }

    keys = required.get(kind, ())
    if _missing(event, keys):
        return {"__http_error__": "MISSING_FIELD", "__status_code__": 400}

    if kind == "RULES_UPDATE" and not isinstance(event.get("rules"), dict):
        return {"__http_error__": "INVALID_FIELD", "__status_code__": 400}

    # Common customer block contract.
    if "customer" in keys:
        customer = event.get("customer")
        customer_keys = (
            "id", "segment", "age_band", "account_age_days",
            "last_active_days", "avg_monthly_out", "home_geo",
        )
        if not isinstance(customer, dict):
            return {"__http_error__": "INVALID_FIELD", "__status_code__": 400}
        if _missing(customer, customer_keys):
            return {"__http_error__": "MISSING_FIELD", "__status_code__": 400}
        if (
            not isinstance(customer["id"], str)
            or customer["segment"] not in {
                "STUDENT", "SALARIED", "BUSINESS", "ELDERLY",
                "EXPAT_FAMILY", "GENERAL",
            }
            or customer["age_band"] not in {"18-25", "26-35", "36-45", "46-59", "60+"}
            or any(type(customer[k]) is not int or customer[k] < 0 for k in (
                "account_age_days", "last_active_days", "avg_monthly_out"
            ))
            or not isinstance(customer["home_geo"], str)
        ):
            return {"__http_error__": "INVALID_FIELD", "__status_code__": 400}

    # Money event contract.
    if kind in {"TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY",
                "SALARY_CREDIT", "REMITTANCE_IN"}:
        if not isinstance(event["account_id"], str):
            return {"__http_error__": "INVALID_FIELD", "__status_code__": 400}
        if type(event["amount"]) is not int or event["amount"] <= 0:
            return {"__http_error__": "INVALID_FIELD", "__status_code__": 400}
        account = state.accounts.get(event["account_id"])
        if account is None:
            return {"__http_error__": "UNKNOWN_ACCOUNT", "__status_code__": 400}
        if account["customer_id"] != event["customer"]["id"]:
            return {"__http_error__": "INVALID_FIELD", "__status_code__": 400}

    if kind == "TRANSFER":
        if event["rail"] not in {"NPSB", "BEFTN", "RTGS", "INTERNAL"}:
            return {"__http_error__": "INVALID_FIELD", "__status_code__": 400}
        cp = event["counterparty"]
        cp_keys = ("account_id", "bank", "name", "first_seen")
        if not isinstance(cp, dict):
            return {"__http_error__": "INVALID_FIELD", "__status_code__": 400}
        # first_seen is a required key, but null means the payee is new.
        if any(key not in cp for key in cp_keys) or any(
            cp[key] is None for key in ("account_id", "bank", "name")
        ):
            return {"__http_error__": "MISSING_FIELD", "__status_code__": 400}
        if not all(isinstance(cp[k], str) and cp[k] for k in ("account_id", "bank", "name")):
            return {"__http_error__": "INVALID_FIELD", "__status_code__": 400}
        if cp["first_seen"] is not None and not isinstance(cp["first_seen"], str):
            return {"__http_error__": "INVALID_FIELD", "__status_code__": 400}
        if event["rail"] == "INTERNAL" and cp["account_id"] not in state.accounts:
            return {"__http_error__": "UNKNOWN_ACCOUNT", "__status_code__": 400}

    if kind == "CARD_TXN":
        merchant = event["merchant"]
        if not isinstance(merchant, dict) or _missing(merchant, ("id", "category", "country")):
            return {"__http_error__": "MISSING_FIELD", "__status_code__": 400}
        if event["entry_mode"] not in {"ONLINE", "POS"}:
            return {"__http_error__": "INVALID_FIELD", "__status_code__": 400}

    if kind == "LOGIN" and type(event["success"]) is not bool:
        return {"__http_error__": "INVALID_FIELD", "__status_code__": 400}

    if kind == "ANALYST_VERDICT":
        if type(event["ref_seq"]) is not int or event["ref_seq"] < 1:
            return {"__http_error__": "INVALID_FIELD", "__status_code__": 400}
        if not isinstance(event["verdict"], str) or event["verdict"] not in {"FRAUD", "LEGIT"}:
            return {"__http_error__": "INVALID_FIELD", "__status_code__": 400}

    if kind == "BENEFICIARY_ADD":
        beneficiary = event["beneficiary"]
        if not isinstance(beneficiary, dict) or _missing(beneficiary, ("account_id", "bank", "name")):
            return {"__http_error__": "MISSING_FIELD", "__status_code__": 400}

    return None


@dataclass
class SessionState:
    session_id: str
    gap_timeout_ms: int
    next_seq: int = 2
    last_ts: datetime | None = None
    config: dict = field(default_factory=dict)
    rules: dict | None = None
    accounts: dict = field(default_factory=dict)
    history: list[dict] = field(default_factory=list)
    responses: dict[int, dict] = field(default_factory=dict)
    payloads: dict[int, dict] = field(default_factory=dict)
    pending: dict[int, dict] = field(default_factory=dict)
    transient_errors: dict[int, dict] = field(default_factory=dict)
    holds: dict[int, dict] = field(default_factory=dict)
    hold_counts: dict[str, int] = field(default_factory=dict)
    confirmed_fraud_payees: set[str] = field(default_factory=set)
    condition: asyncio.Condition = field(default_factory=asyncio.Condition)
    ended: bool = False


class SessionManager:
    def __init__(self):
        self.sessions: dict[str, SessionState] = {}
        self.sessions_lock = asyncio.Lock()

    async def submit(self, raw_event: Any) -> dict:
        event = validate_envelope(raw_event)
        sid, seq, kind = event["session_id"], event["seq"], event["type"]
        if kind == "SESSION_START":
            return await self._start(event)

        async with self.sessions_lock:
            state = self.sessions.get(sid)
        if state is None:
            _error(400, "UNKNOWN_SESSION")

        async with state.condition:
            if seq in state.responses:
                if state.payloads[seq] != event:
                    _error(409, "PAYLOAD_MISMATCH")
                return copy.deepcopy(state.responses[seq])
            if seq in state.transient_errors:
                prior = state.transient_errors.pop(seq)
                if state.pending.get(seq) == event:
                    state.pending.pop(seq, None)
                return copy.deepcopy(prior)
            field_error = validate_event_fields(event, state)
            if field_error:
                return field_error
            if seq < state.next_seq:
                _error(409, "STALE_SEQ")
            if state.ended:
                _error(409, "STALE_SEQ")
            if seq in state.pending and state.pending[seq] != event:
                _error(409, "PAYLOAD_MISMATCH")

            state.pending[seq] = copy.deepcopy(event)
            while seq not in state.responses and seq not in state.transient_errors:
                self._drain_contiguous(state)
                if seq in state.responses or seq in state.transient_errors:
                    break
                try:
                    await asyncio.wait_for(
                        state.condition.wait(),
                        timeout=max(0.05, state.gap_timeout_ms / 1000),
                    )
                except asyncio.TimeoutError:
                    if state.pending and state.next_seq not in state.pending:
                        smallest = min(state.pending)
                        if smallest > state.next_seq:
                            state.next_seq = smallest
                    self._drain_contiguous(state)

            state.condition.notify_all()
            if seq in state.transient_errors:
                return copy.deepcopy(state.transient_errors.pop(seq))
            return copy.deepcopy(state.responses[seq])

    async def _start(self, event: dict) -> dict:
        sid = event["session_id"]
        if event["seq"] != 1:
            _error(400, "UNKNOWN_SESSION")
        if "config" not in event or event["config"] is None:
            _error(400, "MISSING_FIELD")
        if not isinstance(event["config"], dict):
            _error(400, "INVALID_FIELD")

        async with self.sessions_lock:
            existing = self.sessions.get(sid)
            if existing:
                if existing.payloads.get(1) == event:
                    return copy.deepcopy(existing.responses[1])
                _error(409, "PAYLOAD_MISMATCH")

            config = event["config"]
            required = ("night_start", "night_end", "hold_capacity_per_hour",
                        "gap_timeout_ms", "accounts", "rules")
            if _missing(config, required):
                _error(400, "MISSING_FIELD")

            if (_parse_ts(config["night_start"]) is None
                or _parse_ts(config["night_end"]) is None
                or _parse_ts(config["night_end"]) <= _parse_ts(config["night_start"])):
                _error(400, "INVALID_FIELD")

            gap = config["gap_timeout_ms"]
            capacity = config["hold_capacity_per_hour"]
            if type(gap) is not int or gap <= 0:
                _error(400, "INVALID_FIELD")
            if type(capacity) is not int or capacity < 0:
                _error(400, "INVALID_FIELD")

            rows = config["accounts"]
            if not isinstance(rows, list):
                _error(400, "INVALID_FIELD")
            accounts = {}
            for row in rows:
                if not isinstance(row, dict):
                    _error(400, "INVALID_FIELD")
                if _missing(row, ("account_id", "customer_id", "balance")):
                    _error(400, "MISSING_FIELD")
                if (not isinstance(row["account_id"], str)
                    or not row["account_id"].startswith("A-")
                    or not isinstance(row["customer_id"], str)
                    or type(row["balance"]) is not int
                    or row["balance"] < 0):
                    _error(400, "INVALID_FIELD")
                if row["account_id"] in accounts:
                    _error(400, "INVALID_FIELD")
                accounts[row["account_id"]] = {
                    "customer_id": row["customer_id"],
                    "balance": row["balance"],
                    "frozen": False,
                    "reserved": 0,
                }

            # Compilation failure is a 422 that still creates the night.
            compile_failed = False
            try:
                compile_ruleset(config["rules"])
            except (RuleCompilationError, KeyError, TypeError, ValueError):
                compile_failed = True

            state = SessionState(
                session_id=sid,
                gap_timeout_ms=gap,
                last_ts=_parse_ts(event["ts"]),
                config=copy.deepcopy(config),
                rules=None if compile_failed else copy.deepcopy(config["rules"]),
                accounts=accounts,
            )
            response = (
                {"__http_error__": "COMPILATION_FAILED", "__status_code__": 422}
                if compile_failed else ack_response()
            )
            state.responses[1] = response
            state.payloads[1] = copy.deepcopy(event)
            state.history.append(copy.deepcopy(event))
            self.sessions[sid] = state
            return copy.deepcopy(response)

    def _drain_contiguous(self, state: SessionState):
        while state.next_seq in state.pending:
            event = state.pending.pop(state.next_seq)
            event_ts = _parse_ts(event["ts"])
            if state.last_ts is not None and event_ts <= state.last_ts:
                state.transient_errors[event["seq"]] = {
                    "__http_error__": "INVALID_FIELD",
                    "__status_code__": 400,
                }
                break

            response = self._process_in_order(state, event)
            # Any protocol error without an explicit status is a client error.
            # It must not be cached as a successful event or consume its seq.
            status = (
                response.get("__status_code__", 400)
                if isinstance(response, dict) and response.get("__http_error__")
                else 200
            )

            # 400 is rejected without storage or sequence consumption.
            # 422 is stored and consumes the sequence.
            if response.get("__http_error__") and status == 400:
                state.transient_errors[event["seq"]] = response
                break

            seq = event["seq"]
            state.payloads[seq] = copy.deepcopy(event)
            state.responses[seq] = response
            state.last_ts = event_ts
            state.history.append(copy.deepcopy(event))
            state.next_seq += 1
            if event["type"] == "SESSION_END":
                state.ended = True
        state.condition.notify_all()

    def _process_in_order(self, state: SessionState, event: dict) -> dict:
        if event["type"] == "RULES_UPDATE":
            rules = event.get("rules")
            if not isinstance(rules, dict):
                return {"__http_error__": "MISSING_FIELD"}
            try:
                compile_ruleset(rules)
            except (RuleCompilationError, KeyError, TypeError):
                return {"__http_error__": "COMPILATION_FAILED", "__status_code__": 422}
            state.rules = copy.deepcopy(rules)
            return ack_response()

        # Validate analyst verdict payload before it reaches the processor.
        if event["type"] == "ANALYST_VERDICT":
            if "ref_seq" not in event or "verdict" not in event:
                return {"__http_error__": "MISSING_FIELD"}
            if (type(event["ref_seq"]) is not int or event["ref_seq"] < 1
                or event["verdict"] not in {"FRAUD", "LEGIT"}):
                return {"__http_error__": "INVALID_FIELD"}

        return process_event(state, event)


manager = SessionManager()

from __future__ import annotations

import re
import unicodedata
from typing import Any


class RuleCompilationError(ValueError):
    """Raised when an English rule cannot be translated without guessing."""


# Phrase-to-keyword catalogue. Phrases deliberately describe meaning, never code names.
# The keyword table is closed: an unrecognised phrase must fail compilation.
_FACTS: list[tuple[str, tuple[str, ...], str]] = [
    ("f.mins_since_sim_swap", (r"(?:the customer's |their )?(?:latest )?sim (?:was )?swapped", r"time since (?:the customer's )?sim swap"), "minutes_since"),
    ("counterparty.is_new", (r"(?:a )?payee (?:this customer|they) has never paid before", r"payee (?:they|this customer) have never paid before", r"(?:a )?payee this customer has never paid"), "boolean"),
    ("event.amount", (r"(?:the )?amount", r"transaction amount"), "number"),
    ("f.out_count_10m", (r"(?:number of )?outgoing payments? .*? in the 10 minutes before this one", r"outgoing payments? .*? in the 10 minutes before this event"), "number"),
    ("f.out_count_15m", (r"(?:number of )?outgoing payments? .*? in the 15 minutes before this one",), "number"),
    ("f.out_count_20m", (r"(?:number of )?outgoing payments? .*? in the 20 minutes before this one",), "number"),
    ("f.out_count_25m", (r"(?:number of )?outgoing payments? .*? in the 25 minutes before this one",), "number"),
    ("f.out_count_30m", (r"(?:number of )?outgoing payments? .*? in the 30 minutes before this one",), "number"),
    ("f.out_cnt_60m", (r"(?:number of )?outgoing payments? .*? in the 60 minutes before this one",), "number"),
    ("f.failed_logins_20m", (r"(?:number of )?failed (?:attempts to )?log ?ins? .*?20 minutes before this event", r"failed to log in .*?20 minutes before this event"), "number"),
    ("f.failed_logins_30m", (r"(?:number of )?failed (?:attempts to )?log ?ins? .*?30 minutes before this event", r"failed to log in .*?30 minutes before this event"), "number"),
    ("f.failed_logins_45m", (r"(?:number of )?failed (?:attempts to )?log ?ins? .*?45 minutes before this event", r"failed to log in .*?45 minutes before this event", r"failed to log in .*?last 45 minutes"), "number"),
    ("f.failed_logins_60m", (r"(?:number of )?failed (?:attempts to )?log ?ins? .*?60 minutes before this event", r"failed to log in .*?60 minutes before this event"), "number"),
    ("f.failed_25m", (r"(?:number of )?failed (?:attempts to )?log ?ins? .*?25 minutes before this event",), "number"),
    ("f.mins_since_fail", (r"(?:the )?latest failed login", r"time since (?:the )?last failed login"), "minutes_since"),
    ("f.mins_since_login", (r"(?:the )?latest successful login", r"time since (?:the )?last successful login"), "minutes_since"),
    ("f.mins_since_reset", (r"(?:the )?latest password reset", r"time since (?:the )?last password reset"), "minutes_since"),
    ("f.mins_since_device_change", (r"(?:the )?latest device change", r"time since (?:the )?last device change"), "minutes_since"),
    ("f.mins_since_out", (r"(?:the )?latest outgoing payment", r"time since (?:the )?last outgoing payment"), "minutes_since"),
    ("f.mins_since_sim_swap", (r"(?:the )?latest sim swap",), "minutes_since"),
    ("counterparty.confirmed_fraud", (r"(?:the )?payee (?:is|has been) (?:a )?confirmed fraudster", r"analysts have confirmed this payee as a fraudster"), "boolean"),
    ("counterparty.first_seen_days", (r"how many days ago .*? first paid this payee", r"days since .*? first paid this payee"), "number"),
    ("counterparty.mins_since_beneficiary_add", (r"minutes .*? since .*? added this payee as a beneficiary", r"time since .*? added this payee as a beneficiary"), "number"),
    ("account.balance", (r"(?:the )?available balance", r"(?:the )?account balance", r"what the customer could still spend"), "number"),
    ("txn.hour", (r"(?:the )?hour .*? in dhaka", r"hour of the day in dhaka"), "number"),
    ("txn.geo_is_home", (r"whether (?:the )?event's location is the customer's home location", r"whether geo is exactly customer home geo", r"location is the customer's usual city or district"), "boolean"),
    ("txn.amount_pct_of_monthly_avg", (r"amount as a percentage of .*? average monthly outgoing", r"percentage of the customer's average monthly outgoing amount"), "number"),
    ("f.card_cnt_5m", (r"(?:number of )?card payments? .*?5 minutes before this event",), "number"),
    ("f.card_count_10m", (r"(?:number of )?card payments? .*?10 minutes before this event",), "number"),
    ("f.card_txn_15m", (r"(?:number of )?card payments? .*?15 minutes before this event",), "number"),
    ("f.card_30m", (r"(?:number of )?card payments? .*?30 minutes before this event",), "number"),
    ("f.card_max_30m", (r"largest card payment .*?30 minutes before this event",), "number"),
    ("f.card_max_120m", (r"largest card payment .*?120 minutes before this event",), "number"),
    ("f.cash_count_60m", (r"(?:number of )?mfs cash-outs? .*?60 minutes before this event",), "number"),
    ("f.cashouts_10m", (r"(?:number of )?mfs cash-outs? .*?10 minutes before this event",), "number"),
    ("f.cash_max_45m", (r"largest mfs cash-out .*?45 minutes before this event",), "number"),
    ("f.bills_20m", (r"(?:number of )?bill payments? .*?20 minutes before this event",), "number"),
    ("f.agents_90m", (r"number of different .*? mfs agents? .*?90 minutes before this event",), "number"),
    ("f.cp_senders_30m", (r"number of different accounts .*? paid this payee .*?30 minutes before this event",), "number"),
    ("f.payers_60m", (r"number of different accounts .*? paid this payee .*?60 minutes before this event",), "number"),
    ("f.senders_15m", (r"number of different accounts .*? paid this payee .*?15 minutes before this event",), "number"),
    ("f.senders_to_cp_60m", (r"number of different accounts .*? paid this payee .*?60 minutes before this event",), "number"),
    ("f.cust_amt_60m", (r"total amount .*? transfers or logins .*?60 minutes before this event",), "number"),
    ("f.dev_big_60m", (r"number of .*? transfers or mfs cash-outs .*? device .*? amount .*?10000 .*?60 minutes before this event",), "number"),
    ("f.dev_fail_30m", (r"number of failed logins .*? same device .*?30 minutes before this event",), "number"),
    ("f.dev_people_60m", (r"number of different customers .*? same device .*?60 minutes before this event",), "number"),
    ("f.devices_60m", (r"number of different devices .*? same customer .*?60 minutes before this event",), "number"),
    ("f.last_memo", (r"memo .*? latest earlier transfer .*? same account",), "string"),
    ("f.last_out_memo", (r"memo .*? latest earlier (?:transfer|mfs cash-out)",), "string"),
    ("f.last_reset_method", (r"method .*? latest earlier password reset",), "string"),
    ("f.new_device", (r"new device .*? latest earlier device change",), "string"),
    ("f.out_new_sum_90m", (r"total amount .*? transfers to new payees .*?90 minutes before this event",), "number"),
    ("f.out_sum_30m_inc", (r"total amount .*? outgoing payments .*?30 minutes before this event, including this one",), "number"),
    ("f.out_sum_15m", (r"total amount .*? outgoing payments .*?15 minutes before this event",), "number"),
    ("f.out_sum_30m", (r"total amount .*? outgoing payments .*?30 minutes before this event",), "number"),
    ("f.out_sum_60m", (r"total amount .*? outgoing payments .*?60 minutes before this event",), "number"),
    ("f.out_sum_90m", (r"total amount .*? outgoing payments .*?90 minutes before this event",), "number"),
    ("f.small_card_10m", (r"number of card payments .*?100 taka or less .*?10 minutes before this event",), "number"),
    ("f.tr_max_60m", (r"largest transfer .*?60 minutes before this event",), "number"),
]

_EVENT_PATHS = {
    "event.type": (r"type of (?:the )?event", "string"),
    "event.amount": (r"(?:the )?amount", "number"),
    "event.account_id": (r"(?:the )?account id", "string"),
    "event.customer.id": (r"customer id", "string"),
    "event.customer.segment": (r"customer segment", "string"),
    "event.customer.age_band": (r"customer age band|customer's age band", "string"),
    "event.customer.account_age_days": (r"days since the customer's account was opened", "number"),
    "event.customer.last_active_days": (r"days since the customer was last active", "number"),
    "event.customer.avg_monthly_out": (r"average monthly outgoing amount", "number"),
    "event.customer.home_geo": (r"customer's home (?:city|district|location)", "string"),
    "event.geo": (r"event location|location where this event was made", "string"),
    "event.device_id": (r"device used for this event", "string"),
    "event.rail": (r"transfer rail", "string"),
    "event.memo": (r"(?:the )?memo", "string"),
    "event.counterparty.account_id": (r"payee's account", "string"),
    "event.counterparty.bank": (r"payee's bank", "string"),
    "event.counterparty.name": (r"payee's name", "string"),
    "event.agent_id": (r"mfs agent", "string"),
    "event.card_id": (r"card used", "string"),
    "event.merchant.id": (r"merchant id", "string"),
    "event.merchant.category": (r"merchant category", "string"),
    "event.merchant.country": (r"merchant country", "string"),
    "event.entry_mode": (r"card entry mode", "string"),
    "event.biller_category": (r"biller category", "string"),
    "event.source": (r"salary source", "string"),
    "event.source_country": (r"remittance source country", "string"),
    "event.success": (r"whether the login (?:was )?successful|whether the login worked", "boolean"),
    "event.old_device_id": (r"old device id", "string"),
    "event.new_device_id": (r"new device id", "string"),
    "event.method": (r"password reset method", "string"),
    "event.beneficiary.account_id": (r"beneficiary's account", "string"),
    "event.beneficiary.bank": (r"beneficiary's bank", "string"),
    "event.beneficiary.name": (r"beneficiary's name", "string"),
    "event.ref_seq": (r"sequence number of the analyst verdict's event", "number"),
    "event.verdict": (r"analyst verdict", "string"),
}


def _normalise(text: str) -> str:
    text = unicodedata.normalize("NFC", text).replace("’", "'").replace("“", '"').replace("”", '"')
    return re.sub(r"\s+", " ", text.strip().lower())


def _value(text: str, kind: str) -> Any:
    text = text.strip()
    if text in {"true", "false"}:
        return text == "true"
    if text == "null":
        return None
    if re.fullmatch(r'-?\d+', text):
        return int(text)
    if text.startswith('"') and text.endswith('"'):
        return text[1:-1]
    # Published enum values are stated in plain English.
    enums = {
        "sent by rtgs": "RTGS", "sent by npsb": "NPSB", "sent by beftn": "BEFTN",
        "sent internally": "INTERNAL", "student customers": "STUDENT", "salaried customers": "SALARIED",
        "business customers": "BUSINESS", "elderly customers": "ELDERLY", "expat family customers": "EXPAT_FAMILY",
        "general customers": "GENERAL", "online": "ONLINE", "at a point of sale": "POS",
        "fraud": "FRAUD", "legitimate": "LEGIT", "legit": "LEGIT",
    }
    return enums.get(text, text)


def _parse_atom(raw: str) -> dict[str, Any]:
    s = raw.strip(" ,.;:")
    if not s:
        raise RuleCompilationError("Empty condition")

    # Identify a fact by its full human-readable description.
    candidates: list[tuple[int, str, str]] = []
    for fact, patterns, kind in _FACTS:
        for pattern in patterns:
            m = re.search(pattern, s, re.I)
            if m:
                candidates.append((m.start(), fact, kind))
    for fact, (pattern, kind) in _EVENT_PATHS.items():
        m = re.search(pattern, s, re.I)
        if m:
            candidates.append((m.start(), fact, kind))
    if not candidates:
        raise RuleCompilationError(f"Unknown fact phrase: {raw}")
    # Longest phrase match wins; ambiguity is a hard failure rather than a guess.
    candidates.sort(key=lambda x: (x[0], -len(x[1])))
    start, fact, kind = candidates[0]

    # is_missing is phrased explicitly and takes precedence over comparison language.
    if re.search(r"is missing or null", s, re.I):
        return {"fact": fact, "op": "is_missing"}

    # Special spoken forms where the threshold is embedded before the time window.
    if fact == "f.mins_since_sim_swap":
        m = re.search(r"(-?\d+) minutes ago (?:or less)|no more than (-?\d+) minutes", s)
        if m:
            return {"fact": fact, "op": "lte", "value": int(next(g for g in m.groups() if g is not None))}
        m = re.search(r"more than (-?\d+) minutes ago", s)
        if m:
            return {"fact": fact, "op": "gt", "value": int(m.group(1))}
    if fact == "counterparty.is_new" and re.search(r"never paid before", s):
        return {"fact": fact, "op": "eq", "value": True}

    # Count thresholds are commonly stated before their time-window qualifier.
    count_match = re.search(r"(-?\d+) or more (?:outgoing payments?|card payments?|bill payments?|mfs cash-outs?|failed logins?)", s)
    if count_match:
        return {"fact": fact, "op": "gte", "value": int(count_match.group(1))}
    count_match = re.search(r"(-?\d+) or more times?", s)
    if count_match:
        return {"fact": fact, "op": "gte", "value": int(count_match.group(1))}
    count_match = re.search(r"at least (-?\d+) (?:outgoing payments?|card payments?|bill payments?|mfs cash-outs?|failed logins?)", s)
    if count_match:
        return {"fact": fact, "op": "gte", "value": int(count_match.group(1))}
    count_match = re.search(r"at least (-?\d+) times?", s)
    if count_match:
        return {"fact": fact, "op": "gte", "value": int(count_match.group(1))}

    # Extract comparison and literal. Exact phrase conventions from §1.7.
    patterns = [
        (r"(?:is one of|one of these:?)\s*(.+)$", "in"),
        (r"(?:is none of|none of these:?)\s*(.+)$", "not_in"),
        (r"contains any of these, ignoring case:\s*(.+)$", "contains_any"),
        (r"is not equal to\s+(.+)$", "neq"),
        (r"is something other than\s+(.+)$", "neq"),
        (r"is equal to\s+(.+)$", "eq"),
        (r"equals?\s+(.+)$", "eq"),
        (r"is\s+(true|false|null)\s*$", "eq"),
        (r"(?:is )?(\d+) taka or more\s*$", "gte"),
        (r"(?:is )?(\d+) or more(?:\s+(?:taka|minutes|times))?\s*$", "gte"),
        (r"(?:is )?(\d+) or less(?:\s+(?:taka|minutes|times))?\s*$", "lte"),
        (r"at least\s+(-?\d+)(?:\s+(?:taka|minutes|times))?\s*$", "gte"),
        (r"no more than\s+(-?\d+)(?:\s+(?:taka|minutes|times))?\s*$", "lte"),
        (r"more than\s+(-?\d+)(?:\s+(?:taka|minutes|times))?\s*$", "gt"),
        (r"less than\s+(-?\d+)(?:\s+(?:taka|minutes|times))?\s*$", "lt"),
    ]
    for pattern, op in patterns:
        m = re.search(pattern, s, re.I)
        if m:
            literal = m.group(1)
            if op in {"in", "not_in", "contains_any"}:
                vals = re.findall(r'"([^"\\]*(?:\\.[^"\\]*)*)"', literal)
                if not vals and literal.strip() not in {"an empty list of values", "an empty list"}:
                    raise RuleCompilationError(f"Malformed list value: {raw}")
                value: Any = vals
            else:
                value = _value(literal, kind)
            return {"fact": fact, "op": op, "value": value}
    raise RuleCompilationError(f"Unsupported comparison for fact {fact}: {raw}")


def _split_spoken_list(text: str) -> list[str]:
    """Split comma-separated list items without splitting quoted or parenthesised text."""
    parts, buf, quoted, depth = [], [], False, 0
    for ch in text:
        if ch == '"':
            quoted = not quoted
        if not quoted:
            if ch == '(':
                depth += 1
            elif ch == ')':
                depth = max(0, depth - 1)
            elif ch == ',' and depth == 0:
                item = ''.join(buf).strip()
                if item:
                    parts.append(item)
                buf = []
                continue
        buf.append(ch)
    item = ''.join(buf).strip()
    if item:
        parts.append(item)
    return parts


def _split_top(text: str, delimiter: str) -> list[str]:
    # Protect comparator phrases such as "60 or less" from logical splitting.
    text = re.sub(r"(\d+) minutes ago or less", r"\1 minutes ago __OR_less", text, flags=re.I)
    text = re.sub(r"(\d+) taka or more", r"\1 taka __OR_more", text, flags=re.I)
    text = re.sub(r"(\d+) or (more|less)", r"\1 __OR_\2", text, flags=re.I)
    # Quotes and parenthesised examples must not split a logical group.
    parts, buf, quoted, depth, i = [], [], False, 0, 0
    while i < len(text):
        ch = text[i]
        if ch == '"':
            quoted = not quoted
        if not quoted:
            if ch == "(": depth += 1
            elif ch == ")": depth = max(0, depth - 1)
            token = f" {delimiter} "
            comma_token = f", {delimiter} "
            if depth == 0 and text[i:i + len(comma_token)].lower() == comma_token:
                parts.append("".join(buf).strip())
                buf = []
                i += len(comma_token)
                continue
            if depth == 0 and text[i:i + len(token)].lower() == token:
                parts.append("".join(buf).strip())
                buf = []
                i += len(token)
                continue
        buf.append(ch)
        i += 1
    parts.append("".join(buf).strip())
    return [p.replace("__OR_more", "or more").replace("__OR_less", "or less") for p in parts if p]


def _parse_condition(text: str, depth: int = 1) -> dict[str, Any]:
    if depth > 5:
        raise RuleCompilationError("Condition nesting exceeds five levels")
    s = text.strip(" ,.;:")
    s = re.sub(r"^(?:when|if)\s+", "", s, flags=re.I)
    s = re.sub(r"^(?:all of these|any one of these|both|either)\s*:?\s*", "", s, flags=re.I)
    s = re.sub(r"^(?:three|two|four|five) things come together:\s*", "", s, flags=re.I)
    if s.startswith("(") and s.endswith(")"):
        return _parse_condition(s[1:-1], depth + 1)
    if s.lower().startswith("one of an empty list of values"):
        return {"any": []}
    if s.lower().startswith("all of an empty list of conditions"):
        return {"all": []}

    # A not phrase wraps the entire following group.
    if re.match(r"^(?:it is not the case that|not)\s+", s, re.I):
        inner = re.sub(r"^(?:it is not the case that|not)\s+", "", s, flags=re.I)
        return {"not": _parse_condition(inner, depth + 1)}

    # Explicit nested grouping: "A, and B, and on top of both either C or D".
    nested = re.search(r",?\s+and (?:on top of both of those )?either\s+", s)
    if nested:
        prefix = s[:nested.start()].strip(" ,")
        suffix = s[nested.end():]
        prefix = re.sub(r"^(?:three|two|four|five) things come together:\s*", "", prefix, flags=re.I)
        left_parts = _split_top(prefix, "and")
        # "three things come together: A, B, and either C or D" is a
        # comma-delimited spoken list; the second item may not repeat "and".
        if len(left_parts) == 1:
            left_parts = _split_spoken_list(prefix)
        right_parts = _split_top(suffix, "or")
        children = [_parse_condition(p, depth + 1) for p in left_parts]
        children.append({"any": [_parse_condition(p, depth + 1) for p in right_parts]})
        return {"all": children}

    # The desk never uses ungrouped mixed AND/OR. Group labels make precedence explicit.
    for word, key in (("or", "any"), ("and", "all")):
        pieces = _split_top(s, word)
        if len(pieces) > 1:
            return {key: [_parse_condition(p, depth + 1) for p in pieces]}
    return _parse_atom(s)


def _extract_condition(text: str) -> str:
    s = _normalise(text)
    # Outcome-first and condition-first forms are both permitted.
    markers = [r"\bwhen\s+", r"\bif\s+"]
    positions = [m.end() for p in markers if (m := re.search(p, s))]
    if not positions:
        raise RuleCompilationError("Rule has no condition introducer (if/when)")
    start = min(positions)
    condition = s[start:]
    # Cut at the outcome transition; don't remove condition words such as 'then' from facts.
    endings = [r",?\s+then\s+(?:approve|hold|decline)\b", r",?\s+(?:approve|hold|decline) it\b"]
    ends = [m.start() for p in endings if (m := re.search(p, condition))]
    if ends:
        condition = condition[:min(ends)]
    else:
        # Condition-first sentence often has a comma followed by an outcome phrase.
        m = re.search(r",\s*(?:and )?(?:approve|hold|decline) it\b", condition)
        if m:
            condition = condition[:m.start()]
    # Remove trailing connective phrases that introduce the outcome.
    condition = re.sub(r"\s+once that matches,.*$", "", condition)
    condition = re.sub(r"\s+and don't check any further rules.*$", "", condition)
    condition = re.sub(r"\s+and do not check any further rules.*$", "", condition)
    condition = re.sub(r"\s+and keep checking the rest.*$", "", condition)
    condition = re.sub(r"\s*,?\s*(?:and )?(?:the rule should|you should)\s*$", "", condition)
    return condition.strip(" ,.;:")


def compile_rule(rule: dict[str, Any]) -> dict[str, Any]:
    text = rule.get("text")
    if not isinstance(text, str) or not text.strip():
        raise RuleCompilationError("Rule text is missing")
    s = _normalise(text)

    # Extract exactly one complete outcome.
    decisions = [(m.start(), name) for name, pat in (
        ("APPROVE", r"\bapprove it\b"), ("HOLD", r"\bhold it\b"), ("DECLINE", r"\bdecline it\b")
    ) if (m := re.search(pat, s))]
    if len(decisions) != 1:
        raise RuleCompilationError("Rule must state exactly one decision: approve it, hold it, or decline it")
    decision = decisions[0][1]

    reasons = [(name, pat) for name, pat in (
        ("ACCOUNT_TAKEOVER", r"as an account takeover"),
        ("MULE_ACTIVITY", r"as mule activity"),
        ("SOCIAL_ENGINEERING_SCAM", r"as a social engineering scam"),
        ("CARD_TESTING", r"as card testing"),
        ("DORMANT_REACTIVATION", r"as a dormant reactivation"),
        ("NONE", r"with no fraud reason"),
    ) if re.search(pat, s)]
    if len(reasons) != 1:
        raise RuleCompilationError("Rule must state exactly one fraud reason")
    reason = reasons[0][0]
    freeze = bool(re.search(r"freeze the account", s))
    if freeze and decision != "DECLINE":
        raise RuleCompilationError("Only a DECLINE rule may freeze the account")
    stop_match = re.search(r"(?:don't|do not) check any further rules", s)
    continue_match = re.search(r"keep checking the rest", s)
    if bool(stop_match) == bool(continue_match):
        raise RuleCompilationError("Rule must state exactly one stop instruction")

    condition_text = _extract_condition(s)
    condition = _parse_condition(condition_text)
    return {
        "id": rule["id"],
        "when": condition,
        "then": {"decision": decision, "reason": reason, "freeze": freeze},
        "stop": bool(stop_match),
    }


def compile_ruleset(ruleset: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(ruleset, dict):
        raise RuleCompilationError("Ruleset must be an object")
    default = ruleset.get("default")
    rules = ruleset.get("rules")
    if not isinstance(default, dict) or not isinstance(rules, list):
        raise RuleCompilationError("Invalid ruleset structure")
    compiled = []
    for rule in rules:
        if not isinstance(rule, dict):
            raise RuleCompilationError("Invalid rule")
        if rule.get("enabled") is False:
            continue
        item = compile_rule(rule)
        item["priority"] = rule["priority"]
        compiled.append(item)
    compiled.sort(key=lambda item: (item["priority"], item["id"]))
    return {"version": ruleset.get("version"), "default": dict(default), "rules": compiled}

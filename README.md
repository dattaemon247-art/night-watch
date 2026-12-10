# Night Watch — Phase 9 cumulative build

Phase 9 expands the feature engine to cover the complete feature keyword table from Night_Watch_Rule_Language.pdf, including:
- Account/customer/card/device/payee keyed counts and sums
- Per-window failed-login and outgoing-payment counts
- Current-event inclusion/exclusion exactly where specified
- Max, distinct-count, latest-value, and minutes-since features
- Built-in transaction facts and transfer payee facts
- Beneficiary-add recency and confirmed-fraud facts populated by the processor

Run `python -m pytest -q`.

Important: this is a substantial feature-engine expansion, not a claim that the entire challenge is finished. The rule compiler still only recognizes a small subset of natural-language rules, and additional schema/concurrency/ledger conformance tests remain necessary.

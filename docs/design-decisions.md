# Settled Design Decisions

Curated summary of settled owner decisions promoted from `docs/decisions-settled.json` (queried via `python3 scripts/qbox.py search <terms>`).

**Proportionality rule:** Every entry is tagged **`[CORE]`** (primary workflow/contract — design around this) or **`[SECONDARY / EDGE-CASE]`** (infrequent/optional — support cleanly without bloating primary flows, APIs, or schemas). Never extend a rule beyond the context it was stated in.

## Core Decisions `[CORE]`
- *(Example — Q0001 `[CORE]`)* **Idempotent webhook ingestion:** Duplicate event IDs within 7 days return `200 OK` without re-running side effects.

## Secondary & Edge-Case Decisions `[SECONDARY / EDGE-CASE]`
- *(Example — Q0002 `[SECONDARY / EDGE-CASE]`)* **Legacy CSV fallback:** Retain basic UTF-8 BOM stripping on rare manual uploads without changing the primary streaming parser contract.

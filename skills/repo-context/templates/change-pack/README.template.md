---
id: "changes/{{CHANGE_SLUG}}/README"
title: "Change: {{CHANGE_TITLE}}"
kind: change
status: active
touches_canonical:
  - architecture/architecture
  - architecture/data-contracts
invariants_preserved:
  - "Existing API/contract compatibility for unaffected callers"
code_refs: []
updated_at: "{{DATE}}"
---

# Change: {{CHANGE_TITLE}}

[<- Context Index](../../index.md) · [Spec](spec.md) · [Gates](gates.md) · `plan.json` (when orchestrated)

## 1. Goal & Scope
{{CHANGE_GOAL}}

## 2. Decisions (Do Not Reopen Mid-Build)

| # | Decision | Rationale |
|---|---|---|
| D1 | {{DECISION}} | {{RATIONALE}} |

## 3. Out of Scope & Do Not Touch
- {{OUT_OF_SCOPE_ITEM}}

## 4. Fold-In Checklist (Mandatory on Completion)
1. Run read-only `verify` (compare `git diff` and implementation against `spec.md` deltas and `gates.md` tasks/gates) before editing canonical docs.
2. Apply all `ADDED` / `MODIFIED` / `REMOVED` deltas to every document listed in `touches_canonical` so `updated_at >= {{DATE}}` and advance `verified_commit`.
3. Archive or mark `status: superseded` any canonical doc whose feature was removed.
4. Move screenshots and raw gate logs to `.evidence/{{CHANGE_SLUG}}/`; write concise `report.md`, set this document's `status` to `completed`, and move the folder to `context/changes/archive/{{CHANGE_SLUG}}/`.
5. Run `validate-context.mjs --repo . --strict`.

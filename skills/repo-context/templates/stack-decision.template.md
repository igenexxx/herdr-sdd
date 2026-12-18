---
id: architecture/stack-decision
title: Stack Decision Record
kind: canonical
status: draft
owns:
  - stack-decisions
  - reversal-triggers
code_refs: []
platform_refs: []
updated_at: "{{DATE}}"
---

# Stack Decision Record

[<- Context Index](../index.md)

## 1. Summary in Five Lines

1. **Runtime & Language:** {{RUNTIME_CHOICE}}
2. **Data & Storage:** {{STORAGE_CHOICE}}
3. **Auth & Identity:** {{AUTH_CHOICE}}
4. **AI / Compute:** {{AI_OR_COMPUTE_CHOICE}}
5. **Infrastructure & Delivery:** {{INFRA_CHOICE}}

## 2. Decisions

### D1. {{DECISION_TITLE}}

| Option | Verdict | Rationale |
|---|---|---|
| **{{CHOSEN_OPTION}}** | **Chosen** | {{CHOSEN_WHY}} |
| {{REJECTED_OPTION}} | Rejected | {{REJECTED_WHY}} |

## 3. What Would Change These Decisions

| Trigger / Finding | Reversal Action |
|---|---|
| {{SPIKE_OR_PROD_FAILURE}} | {{FALLBACK_DECISION}} |

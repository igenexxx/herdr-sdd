---
id: "changes/{{CHANGE_SLUG}}/spec"
title: "Spec: {{CHANGE_TITLE}}"
kind: change
status: active
code_refs: []
updated_at: "{{DATE}}"
---

# Technical Spec: {{CHANGE_TITLE}}

[<- Change Overview](README.md)

## 1. Requirement & Contract Deltas

### ADDED
- {{NEW_REQUIREMENT_OR_CONTRACT}}

### MODIFIED
<!-- Include the complete updated text of each modified requirement so fold-in is unambiguous -->
- {{COMPLETE_UPDATED_REQUIREMENT}}

### REMOVED
- {{REMOVED_REQUIREMENT_OR_NONE}}

## 2. Module-by-Module Plan
- **Backend / Core:** {{BACKEND_CHANGES}}
- **Frontend / CLI:** {{FRONTEND_CHANGES}}
- **Infrastructure / Permissions:** {{INFRA_CHANGES}}

## 3. Security & Guardrail Impact
- Verify against [guardrails-and-nfr.md](../../architecture/guardrails-and-nfr.md): {{GUARDRAIL_NOTES}}

---
id: "changes/{{CHANGE_SLUG}}/gates"
title: "Gates: {{CHANGE_TITLE}}"
kind: change
status: active
code_refs: []
updated_at: "{{DATE}}"
---

# Implementation Tasks & Acceptance Gates: {{CHANGE_TITLE}}

[<- Change Overview](README.md)

## 1. Atomic Implementation Tasks
<!-- Keep gates.md immutable inside parallel worker worktrees to prevent merge conflicts and reward hacking;
     herdr-orchestrate hydrates live state from `plan.json` into `.orchestrator/state.json` and checks off tasks once during `fold`. -->
- [ ] **T1:** {{ATOMIC_TASK_DESCRIPTION}} — `{{TARGET_FILE_OR_SYMBOL}}` + unit test
- [ ] **T2:** {{ATOMIC_TASK_DESCRIPTION}} — `{{TARGET_FILE_OR_SYMBOL}}` + integration test

## 2. Automated Verification
- [ ] `npm run lint && npm run typecheck && npm test`
- [ ] `node ~/.agents/skills/repo-context/scripts/validate-context.mjs --repo . --strict`

## 3. Live / End-to-End Gates

| Gate | Command / Procedure | Expected Result | Evidence Path (`.evidence/`) |
|---|---|---|---|
| G1 | {{LIVE_CHECK_PROCEDURE}} | {{EXPECTED_OUTPUT}} | `.evidence/{{CHANGE_SLUG}}/g1.txt` |

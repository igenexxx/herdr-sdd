---
id: index
title: "{{PROJECT_NAME}} — Context Index"
kind: index
status: draft
change_backend: repo-context
owns:
  - context-map
  - reading-order
  - conflict-precedence
code_refs: []
platform_refs: []
updated_at: "{{DATE}}"
---

# {{PROJECT_NAME}} — Context Index

> Canonical map of this repository. Start here, then follow the route for your task.

**Status:** `draft` (update to `active` once implementation starts) | **Last updated:** {{DATE}}

## 1. What We Are Building (One Paragraph)

{{ONE_PARAGRAPH_PITCH}}

## 2. Document Map

| Area | Document | Owns (SSOT) |
|---|---|---|
| Overview | [overview/vision.md](overview/vision.md) | Problem, principles, scenarios, explicit out of scope |
| Overview | [overview/glossary.md](overview/glossary.md) | Ubiquitous domain language |
| Architecture | [architecture/stack-decision.md](architecture/stack-decision.md) | Stack decisions D1..Dn and reversal triggers |
| Architecture | [architecture/architecture.md](architecture/architecture.md) | Components, state machines, API/event routes |
| Architecture | [architecture/data-contracts.md](architecture/data-contracts.md) | Schemas, storage keys, wire formats |
| Architecture | [architecture/guardrails-and-nfr.md](architecture/guardrails-and-nfr.md) | AuthN/AuthZ, PII/residency, secrets, edge/SSRF, DB/DLQ, FinOps |
| Architecture | [architecture/conventions.md](architecture/conventions.md) | Repo layout, playbook skill mapping, local scripts |
| Design (optional) | [design/ui-spec.md](design/ui-spec.md) | Design-First spec (Claude Design in Claude Code / Google Stitch in Antigravity), tokens, screen matrix |
| Discussion | [discussion/open-questions.md](discussion/open-questions.md) | Product defaults and Stage 0 technical spikes |
| Plan | [plan/roadmap.md](plan/roadmap.md) | Stages and live acceptance gates |

## 3. Reading Routes (Progressive Disclosure)

1. **New to the project:** `overview/vision` -> `architecture/stack-decision` -> `architecture/architecture` -> `plan/roadmap`
2. **Before writing code:** `discussion/open-questions` -> `architecture/guardrails-and-nfr` -> `architecture/data-contracts` -> `architecture/conventions`
3. **Building UI (Design-First):** `design/ui-spec` -> `design/tokens.json` (auto-selects Claude Design in Claude Code or Google Stitch in Antigravity)
4. **Executing an iteration:** `context/changes/<slug>/README.md` -> `spec.md` -> `gates.md` (completed packs live in `context/changes/archive/`; if `change_backend: openspec`, follow `openspec/changes/`)

## 4. Conflict Precedence

- Each doc owns the topics listed in its `owns` frontmatter. Link instead of duplicating.
- When documents disagree: `data-contracts.md` wins for schemas/formats, `guardrails-and-nfr.md` wins for security/residency/cost bounds, `architecture.md` wins for runtime behaviour, `stack-decision.md` wins for technology choices.

## 5. Key Facts at a Glance

| Fact | Value |
|---|---|
| Primary runtime / language | {{RUNTIME_STACK}} |
| Region / data residency | {{REGION_AND_RESIDENCY}} |
| AuthN / AuthZ | {{AUTH_SUMMARY}} |
| Monthly idle cost target | {{IDLE_COST_TARGET}} |

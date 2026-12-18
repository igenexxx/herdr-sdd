# {{PROJECT_NAME}} — Agent Entry Point

> Read this file first. Canonical specs live in [context/index.md](context/index.md).

## 1. Status & Scope
- **Status:** `{{STATUS}}` (`draft` | `active` | `maintenance`)
- **Purpose:** {{ONE_LINE_PURPOSE}}
- **Stack:** {{STACK_SUMMARY}}
- **Platform context:** {{PLATFORM_CONTEXT_LINK_OR_NONE}}

## 2. Where to Read Next
1. **Orient:** [context/index.md](context/index.md) (one-paragraph pitch, reading routes, key facts)
2. **Architecture & Contracts:** [context/architecture/architecture.md](context/architecture/architecture.md), [context/architecture/data-contracts.md](context/architecture/data-contracts.md)
3. **Production Guardrails:** [context/architecture/guardrails-and-nfr.md](context/architecture/guardrails-and-nfr.md)
4. **UI Design-First (if applicable):** [context/design/ui-spec.md](context/design/ui-spec.md) (Claude Design in Claude Code; Google Stitch in Antigravity)
5. **Active Changes:** `context/changes/<YYYY-MM-DD>-<slug>/` (or `openspec/changes/` when `change_backend: openspec`)

## 3. Active Engineering Skills / Playbooks
- Load applicable global skills before writing code: {{ACTIVE_SKILLS_LIST}}
- Project-specific overrides and path mappings: [context/architecture/conventions.md](context/architecture/conventions.md)

## 4. Verification Commands
```bash
npm run lint && npm run typecheck && npm test
node ~/.agents/skills/repo-context/scripts/validate-context.mjs --repo . --strict
```

## 5. Non-Negotiable Rules
- Never create `context2/`, `context3/`, or duplicate sibling specs; use `context/changes/<slug>/` (or `openspec/changes/` if `change_backend: openspec`), verify before folding, and archive completed packs to `context/changes/archive/`.
- Keep binary screenshots, raw logs, and test dumps out of `context/` (store in `.evidence/`).
- Never hardcode machine-local absolute paths, secrets, or volatile cloud config in docs or source.
- Check [context/architecture/guardrails-and-nfr.md](context/architecture/guardrails-and-nfr.md) before adding external calls, auth routes, or DB indexes.

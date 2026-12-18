# Taxonomy, SSOT & Multi-Repo Precedence

## 1. Canonical State vs Change Packs vs Evidence
1. **Canonical (`context/`):** Describes **only** the current active architecture and active target scope. Never clone `context2/`, `context3/`, etc.
2. **Change Packs (`context/changes/<YYYY-MM-DD>-<slug>/`):** Active scoped delta (`README.md`, `spec.md` with `ADDED`/`MODIFIED`/`REMOVED` sections, `gates.md` with atomic tasks + gates). Always declares `touches_canonical`. On completion (`fold`), write concise `report.md` and move the folder to `context/changes/archive/<YYYY-MM-DD>-<slug>/`.
3. **Archive (`context/archive/` & `context/changes/archive/`):** Historical/superseded canonical specs (`status: superseded` or `archived`) and immutable audit logs of folded change packs. Excluded from active canonical markdown budgets (`CTX-011`) and active link/ref checks; `CTX-008` still enforces fold-in integrity.
4. **Evidence (`.evidence/`):** Gitignored or externalized binary screenshots, raw CI logs, and migration dumps (`> 50 KB`). Never store `.png`/`.jpg`/`.webp` inside `context/`.
5. **OpenSpec Interop (`change_backend: openspec`):** When a repository uses `@fission-ai/openspec`, `openspec/changes/` is the sole active feature change tracker and `context/changes/` must contain zero active packs (`CTX-015`). See [openspec-interop.md](openspec-interop.md).

## 2. Multi-Repo Platform Context (SSOT)
When multiple repositories form one platform:
- Keep cross-repo contracts (shared SSO, design system rollout, region topology, environment inventory) in a parent `platform-context/` folder.
- Product repos reference `platform_refs` in frontmatter or relative docs instead of copy-pasting identical `.md` files across repositories.
- Never hardcode machine-local paths (`/Users/...`, `/home/...`, `~/.claude/...`). Use repo-relative paths or workspace-root placeholders.

## 3. Conflict Precedence Hierarchy
1. `architecture/data-contracts.md` — wire formats, storage keys, JSON/Zod schemas.
2. `architecture/guardrails-and-nfr.md` — security invariants, data residency, FinOps bounds.
3. `architecture/architecture.md` — runtime flows, state machines, API routes.
4. `architecture/stack-decision.md` — technology selection and reversal triggers.
5. `context/changes/<slug>/spec.md` (or active `openspec/changes/<id>/` when `change_backend: openspec`) — overrides canonical docs **only while active**; must fold/archive on completion.

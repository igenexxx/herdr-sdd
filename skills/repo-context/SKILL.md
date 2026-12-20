---
name: repo-context
description: >-
  Manages the full lifecycle of repository engineering context (`AGENTS.md` and `context/`):
  greenfield initialization (`init`), brownfield reverse-engineering (`bootstrap`),
  read-only architectural discovery (`explore`), scoped Delta Spec change packs (`change`),
  independent pre-fold verification (`verify`), post-build consolidation & archiving (`fold`),
  drift/hygiene checks (`audit`), git-aware semantic drift (`CTX-017`), and external change-backend
  interop (`change_backend: openspec|spec-kit|kiro|beads`).
  Trigger whenever creating project context, exploring or planning an architecture/feature iteration,
  bootstrapping documentation for an existing codebase, verifying or consolidating docs after a build,
  or auditing repositories for context drift, missing guardrails, or external SDD backend conflicts.
license: MIT
compatibility: "Requires Node.js 20+ (ESM stdlib only) on macOS, WSL2, or Linux."
metadata:
  author: igenexxx
  version: "2.0.0"
---

# Repo Context Lifecycle Skill

Manage project knowledge as a single living SSOT (`AGENTS.md` + `context/`), replacing one-off `BUILD_PROMPT.md` snapshots and `context{N}` sprawl with validated canonical docs, Delta Spec change packs, independent pre-fold verification, and archived change audit logs.

## 1. Mode Dispatch

Select the mode from the user's request and repository state:

| Mode | Trigger Condition | Primary Output | Validator Mode |
|---|---|---|---|
| **`init`** | New project/service from idea or PRD (no code yet) | Root `AGENTS.md` + canonical `context/` | `--mode init` |
| **`bootstrap`** | Existing codebase without `context/` | `AGENTS.md` + code-verified `context/` | `--mode active` |
| **`explore`** | Complex idea needing discovery before committing to a spec | Structured options, edge cases, open questions (read-only) | Read-only |
| **`change`** | Non-trivial feature/migration changing contracts or behavior | `context/changes/<YYYY-MM-DD>-<slug>/` (or external backend if interop) | `--mode active` |
| **`verify`** | Implementation finished; check code vs spec before folding | Read-only drift & completeness report (no doc edits) | `--mode active` |
| **`fold`** | Verified implementation; merge deltas & archive change | Updated canonical docs + `context/changes/archive/<slug>/` | `--mode active --strict` |
| **`audit`** | Read-only check for drift, bloat, or broken refs | Scorecard + `validate-context.mjs --json` | `--mode active` |

**When to skip `change` (Zero Ceremonial Tax):** Skip creating a change pack for localized bugfixes, copy tweaks, or pure internal refactors that do **not** alter public APIs, data contracts, guardrails, or documented architecture. Update affected `code_refs` or canonical docs directly if needed and run `audit`.

## 2. Hard Invariants (Never Violate)

1. **Ban `context{N}` folders:** Never create `context2/`, `context3/`, etc. Use `context/changes/<YYYY-MM-DD>-<slug>/` (or a single declared external backend `openspec`, `spec-kit`, `kiro`, or `beads` — never two active trackers simultaneously).
2. **YAML Frontmatter everywhere:** Every `.md` under active `context/` (outside `archive/` and `changes/archive/`) MUST conform to [frontmatter.schema.json](schemas/frontmatter.schema.json).
3. **Zero machine-local paths:** Never write `/Users/...`, `/home/...`, `C:\Users\...`, or `~/.claude/...` inside repo docs.
4. **No binary bloat in `context/`:** Keep screenshots, test logs, and dumps (`> 50 KB`) in `.evidence/` (gitignored). Keep `.mmd` sources and compact `.svg` (`<= 100 KB`) only.
5. **Mandatory Defaults & Fallbacks:** Every owner question in `open-questions.md` MUST have a `Default`; every Stage 0 spike MUST have `If it fails`.
6. **Production Guardrails required:** Every repo MUST include `context/architecture/guardrails-and-nfr.md` covering all 6 pillars in [guardrails-matrix.md](references/guardrails-matrix.md).
7. **Archive folded changes:** Completed change packs MUST move from `context/changes/` into `context/changes/archive/<YYYY-MM-DD>-<slug>/` so active context budgets remain clean.

## 3. Execution Workflows

### Mode `init` (Greenfield)
1. Call `agent-memory` (`memory_recall`, when installed) for user/org conventions and check if a parent `platform-context/` or external backend (`openspec/`, `.specify/`, `.kiro/specs/`, `.beads/`) exists.
2. Ask only irreducible product/scope ambiguities in one `ask_question` call; assign explicit `Default`s for everything else.
3. Instantiate from `templates/`:
   - Root [AGENTS.root.template.md](templates/AGENTS.root.template.md) -> `AGENTS.md` (`<= 60` lines)
   - [index.template.md](templates/index.template.md) -> `context/index.md` (`status: draft`, set `change_backend` if an external backend is present)
   - [stack-decision.template.md](templates/stack-decision.template.md) -> `context/architecture/stack-decision.md`
   - [guardrails-and-nfr.template.md](templates/guardrails-and-nfr.template.md) -> `context/architecture/guardrails-and-nfr.md`
   - [open-questions.template.md](templates/open-questions.template.md) -> `context/discussion/open-questions.md`
   - If the project has a UI: instantiate [ui-spec.template.md](templates/ui-spec.template.md) -> `context/design/ui-spec.md`, auto-selecting `claude-design` (Claude Code) or `google-stitch` (Antigravity) per [design-backends.md](references/design-backends.md).
   - Plus `overview/vision.md`, `overview/glossary.md`, `architecture/architecture.md`, `architecture/data-contracts.md`, `architecture/conventions.md`, `plan/roadmap.md`.
4. Run validator (`--mode init`). Run **required** `egm` spec review (`google/elephant-goldfish-model` — `egm-design` and `egm-implementation-readiness`, or cross-tab `/egm:egm-review` via `herdr-orchestrate`; see [review-protocol.md](references/review-protocol.md)).

### Mode `bootstrap` (Brownfield)
1. Inspect the codebase via `codebase-memory-mcp` (`get_architecture`, `search_graph`, `check_index_coverage` — when installed; otherwise standard repo search), package manifests, infra files, and any existing external tracker (`openspec/`, `.specify/`, `.kiro/specs/`, `.beads/`).
2. Generate `AGENTS.md` and canonical `context/` with `status: active`, documenting **only verified facts** and populating `code_refs` with real paths.
3. Record gaps, missing guardrails, and unverified assumptions in `discussion/open-questions.md` and `architecture/guardrails-and-nfr.md`.
4. Run validator (`--mode active`).

### Mode `explore` (Read-Only Architectural Discovery)
1. **Editing code or canonical docs is forbidden in this mode.**
2. Inspect affected modules via `codebase-memory-mcp` (when installed; otherwise standard repo search), read `context/index.md` and relevant canonical docs, and recall prior decisions via `agent-memory` (`memory_recall`, when installed).
3. Present concrete architectural options, trade-offs, hidden edge cases, guardrail impacts, and open questions. When aligned, propose transitioning to `change`.

### Mode `change` (Feature / Iteration Delta)
1. Check `context/index.md`: if an external `change_backend` (`openspec`, `spec-kit`, `kiro`, or `beads`) is enabled, delegate feature tracking to that backend per [openspec-interop.md](references/openspec-interop.md) instead of creating a duplicate pack in `context/changes/`.
2. Otherwise read only the canonical docs on the relevant reading route and create `context/changes/<YYYY-MM-DD>-<slug>/{README,spec,gates}.md` from `templates/change-pack/`.
3. List every affected canonical doc ID in `touches_canonical`, list `invariants_preserved`, write explicit `### ADDED` / `### MODIFIED` / `### REMOVED` deltas in `spec.md`, and break implementation into atomic `- [ ]` tasks in `gates.md`.
4. For multi-unit or `herdr-orchestrate` deliveries, also generate `context/changes/<YYYY-MM-DD>-<slug>/plan.json` from [plan.template.json](templates/change-pack/plan.template.json) ([change-plan.schema.json](schemas/change-plan.schema.json)) with explicit `dependsOn`, disjoint `ownedPaths` per parallel `write` unit, minimal `readRoute`, `immutablePaths`, `verifyCmds`, and optional `budgetUsd`, `fallbackKinds`, `vcsMode` (`auto|git|jj`), and per-unit remote fields (`machine`, `remoteCwd`).
5. Run validator (`--mode active`) so `CTX-016` verifies DAG acyclicity, disjoint `ownedPaths`, and valid `readRoute` targets before a single agent spawns.

### 3a. Autonomous Marathon Pipeline (`repo-context` -> `herdr-orchestrate` -> `herdr-hud`)
For multi-hour / multi-day greenfield builds (`init` -> `plan/roadmap.md` Slices `1..N`) or large features:
1. **Slice Compile:** Materialize Slice `K` into `context/changes/<YYYY-MM-DD>-slice-<K>-<slug>/{README,spec,gates}.md` + `plan.json`.
2. **Pre-Flight Readiness:** Run `validate-context.mjs --repo . --mode active` (`CTX-001`..`CTX-017` = 0 errors; canonical docs in active `touches_canonical` are exempt from `CTX-017` until fold) and parallel `egm-design` + `egm-implementation-readiness` + `egm-zoom-out` critique ([review-protocol.md](references/review-protocol.md)) so zero ambiguities stall overnight workers.
3. **Execute & Observe:** Hand `plan.json` to `herdr-orchestrate` (`orch-guard.py hydrate`), which drives isolated worktree waves, Refinery rebase/anti-cheat verification, and live `herdr-hud` SDD telemetry + `herdr-hud watch` supervisor. Keep `gates.md` / `spec.md` / `plan.json` immutable during parallel worktree builds.
4. **Close Slice:** Run `verify` -> `fold` (as final `docs` unit, passing `validate-context.mjs --strict`), rotate Lead shift, and advance to Slice `K+1`.

### Mode `verify` (Read-Only Pre-Fold Verification)
1. **Do not edit canonical docs or fold yet.**
2. Inspect `git diff` / `git status` and actual source files against every `ADDED` / `MODIFIED` / `REMOVED` requirement in `changes/<slug>/spec.md`, every atomic task and gate in `gates.md`, and `architecture/guardrails-and-nfr.md`.
3. Report missing scenarios, unchecked tasks, broken invariants, or undocumented scope drift. Only proceed to `fold` once discrepancies are resolved (either by fixing code or explicitly updating `spec.md`).

### Mode `fold` (Post-Build Consolidation & Archiving)
1. Require a clean `verify` pass first (never silently rewrite specs to mask buggy implementation).
2. Apply all `ADDED` / `MODIFIED` / `REMOVED` deltas to every canonical doc listed in `touches_canonical` (advance `updated_at`, `verified_commit`, and `code_refs`). Flip `index.md` from `draft` to `active` if code now exists.
3. Move superseded canonical docs to `context/archive/` with `status: superseded`.
4. Move heavy logs/screenshots to `.evidence/<slug>/`, write concise `report.md`, set `README.md` `status: completed`, move the completed folder to `context/changes/archive/<YYYY-MM-DD>-<slug>/`, and persist key decisions via `agent-memory` (`memory_store`, when installed).
5. Run validator (`--mode active --strict`).

### Mode `audit` (Read-Only Health Check)
1. Run `node <REPO_CONTEXT_SKILL_DIR>/scripts/validate-context.mjs --repo <path> --json` (or `--workspace <path> --json`), where `<REPO_CONTEXT_SKILL_DIR>` is the directory containing this `SKILL.md` (e.g. `~/.agents/skills/repo-context`).
2. Cross-check `code_refs` and architecture claims against `codebase-memory-mcp` (when installed; otherwise direct source checks).
3. Report violations grouped by rule ID (`CTX-001`..`CTX-017`), drift severity, and concrete remediation steps without editing files.

## 4. Deterministic Validator Command

```bash
# Single repository (pass --no-git-drift to skip CTX-017 git diff checks)
node <REPO_CONTEXT_SKILL_DIR>/scripts/validate-context.mjs --repo . --mode active --strict

# Multi-repo workspace audit (JSON) — also exposed via MCP tool `sdd_validate_context` on `herdr-sdd-mcp`
node <REPO_CONTEXT_SKILL_DIR>/scripts/validate-context.mjs --workspace . --json
```

Reference rules and external config:
- Dual Design-First workflow (Claude Design / Google Stitch): [design-backends.md](references/design-backends.md)
- External SDD backend interop (`openspec`, `spec-kit`, `kiro`, `beads`): [openspec-interop.md](references/openspec-interop.md)
- Taxonomy & SSOT rules: [taxonomy-and-precedence.md](references/taxonomy-and-precedence.md)
- Guardrails matrix: [guardrails-matrix.md](references/guardrails-matrix.md)
- Validator thresholds & patterns: [config/validator-rules.json](config/validator-rules.json)

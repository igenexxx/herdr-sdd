# repo-context

An Agent Skill and zero-dependency Node.js validator for managing the full lifecycle of repository engineering context (`AGENTS.md` + `context/`).

## Core Architecture

Rather than maintaining one-off prompt snapshots (`BUILD_PROMPT.md`) or stacking numbered directories (`context2/`, `context3/`), `repo-context` enforces a three-layer separation:

1. **Canonical Context (`context/`):** Single living Source of Truth (SSOT) describing the current active architecture, data contracts, guardrails, and roadmap.
2. **Change Packs (`context/changes/<YYYY-MM-DD>-<slug>/`):** Active scoped feature/iteration deltas (`README.md`, `spec.md` with `ADDED`/`MODIFIED`/`REMOVED` sections, `gates.md` with atomic tasks + gates, and optional executable `plan.json` for `herdr-orchestrate` validated by `CTX-016`) that declare `touches_canonical`, pass read-only `verify`, fold back into canonical docs, and archive to `context/changes/archive/<YYYY-MM-DD>-<slug>/`.
3. **Evidence (`.evidence/`):** Gitignored storage for binary screenshots, raw CI logs, and large dumps (`> 50 KB`), keeping `context/` lean and LLM-friendly.
4. **Dual Design-First (`claude-design` | `google-stitch`):** Automatically selects Claude Design (`Artifact`) in Claude Code or Google Stitch (`stitch::*` MCP skills) in Google Antigravity via [design-backends.md](references/design-backends.md) and `context/design/ui-spec.md`.
5. **Multi-Backend SDD Interop (`change_backend: openspec|spec-kit|kiro|beads`):** Coexistence mode for repositories running OpenSpec (`openspec/`), GitHub Spec Kit (`.specify/` + `.specify/specs/` or `specs/`), Kiro (`.kiro/specs/`), or Beads (`.beads/` + `.beads/issues.jsonl`), partitioning architectural SSOT (`context/`) from feature delivery via [openspec-interop.md](references/openspec-interop.md) and `CTX-015`.
6. **Git-Aware Semantic Drift (`CTX-017`):** Flags active canonical docs whose `code_refs` accumulated significant git churn since `verified_commit`, while automatically exempting canonical docs declared in active change `touches_canonical` until fold (opt out with `--no-git-drift`).

## Repository Layout

```text
repo-context/
├── SKILL.md                             # Skill router and lifecycle workflows
├── package.json                         # Zero-dependency ESM package (Node >= 20)
├── config/
│   └── validator-rules.json             # Externalized budgets, regex patterns, severities
├── schemas/
│   ├── change-plan.schema.json          # JSON Schema (2020-12) for executable change plan.json
│   ├── frontmatter.schema.json          # JSON Schema (2020-12) for context YAML headers
│   └── validator-config.schema.json     # JSON Schema (2020-12) for validator-rules.json
├── references/
│   ├── design-backends.md               # Dual Design-First workflow (Claude Design / Google Stitch)
│   ├── openspec-interop.md              # Coexistence with OpenSpec, Spec Kit, Kiro, and Beads
│   ├── taxonomy-and-precedence.md       # SSOT ownership and multi-repo precedence
│   ├── guardrails-matrix.md             # 6 mandatory production/security pillars
│   └── review-protocol.md               # Required egm plugin & optional codebase-memory / agent-memory
├── templates/
│   ├── AGENTS.root.template.md          # Root agent entry point (<= 60 lines)
│   ├── index.template.md                # Context map, reading routes, precedence
│   ├── stack-decision.template.md       # Decisions + reversal triggers
│   ├── open-questions.template.md       # Owner defaults + Stage 0 spikes ("If it fails")
│   ├── guardrails-and-nfr.template.md   # Production guardrails + FinOps cost model
│   ├── ui-spec.template.md              # UI Design-First spec (claude-design | google-stitch)
│   └── change-pack/                     # Scoped iteration templates (README, spec, gates, plan.json)
└── scripts/
    ├── validate-context.mjs             # CLI & programmatic validator
    ├── validate-context.test.mjs        # Automated test suite (node:test)
    └── lib/                             # Pure modular rule engine and parsers
```

## Target Repository Layout

```text
<repo-root>/
├── AGENTS.md                            # Root entry point linking to context/index.md
├── context/
│   ├── index.md                         # Pitch, document map, reading routes, precedence
│   ├── overview/                        # vision.md, glossary.md
│   ├── architecture/                    # stack-decision.md, architecture.md, data-contracts.md, guardrails-and-nfr.md, conventions.md
│   ├── design/                          # Optional ui-spec.md
│   ├── discussion/                      # open-questions.md
│   ├── plan/                            # roadmap.md
│   ├── changes/                         # Active change packs (Delta Specs + atomic tasks)
│   │   └── archive/                     # Folded & archived change packs (immutable audit log)
│   └── archive/                         # Superseded canonical docs (status: superseded)
└── .evidence/                           # Screenshots and raw logs (outside context/)
```

## Installation

Link this repository into your global agent skill directories:

```bash
ln -s /path/to/repo-context ~/.agents/skills/repo-context
ln -s ../../../.agents/skills/repo-context ~/.gemini/config/skills/repo-context
```

Or install using your skills CLI (`npx skills add /path/to/repo-context`).

## Operational Modes

| Mode | When to Use | Primary Output |
|---|---|---|
| `init` | Greenfield project from idea or PRD | Root `AGENTS.md` + canonical `context/` (`status: draft`) |
| `bootstrap` | Existing codebase without `context/` | `AGENTS.md` + code-verified `context/` (`status: active`) |
| `explore` | Complex architectural idea before committing to a spec | Read-only trade-off analysis, edge cases, open questions |
| `change` | Non-trivial feature or migration changing contracts/behavior | `context/changes/<YYYY-MM-DD>-<slug>/{README,spec,gates}.md` (or `/openspec` if interop) |
| `verify` | Implementation finished; independent check before folding | Read-only drift & completeness report (`git diff` vs `spec.md` + `gates.md`) |
| `fold` | Verified build; merge deltas & archive change | Updated canonical docs, archived pack in `context/changes/archive/`, superseded docs in `context/archive/` |
| `audit` | Read-only drift, bloat, and link integrity check | JSON/text scorecard via `validate-context.mjs` |

## Validator CLI Usage

```bash
# Validate a single repository (strict mode fails on warnings too)
node scripts/validate-context.mjs --repo /path/to/repo --mode active --strict

# Audit every repository in a workspace as JSON
node scripts/validate-context.mjs --workspace /path/to/repos --json

# Run unit tests (also exposed to MCP clients via `sdd_validate_context` on `herdr-sdd-mcp`)
npm test
```

### Options
- `--repo <path>` — Validate a single repository (defaults to current working directory when `--workspace` is omitted).
- `--workspace <path>` — Discover and audit all repositories inside a workspace directory.
- `--mode <init|active>` — `init` permits `status: draft` on `index.md` when code exists; `active` (default) enforces `CTX-006`.
- `--config <path>` — Custom `validator-rules.json` path.
- `--no-git-drift` — Skip `CTX-017` git-aware semantic drift checks (supported for both `--repo` and `--workspace`).
- `--strict` — Exit with code `1` on warnings as well as errors.
- `--json` — Emit machine-readable JSON output.

## Validation Rules (`CTX-001`..`CTX-017`)

| Rule | Default Severity | What It Enforces |
|---|---|---|
| `CTX-001` | `error` | Forbids `context2/`..`context{N}/` directories and flags missing `context/` |
| `CTX-002` | `error` | Validates YAML frontmatter presence, `id`, `kind`, `status`, `updated_at`, `design_backend`, `change_backend`, and `touches_canonical` on change `README.md` |
| `CTX-003` | `error` | Enforces unique SSOT topic ownership (`owns` arrays must not overlap across active canonical docs) |
| `CTX-004` | `error` | Verifies all relative markdown links in `AGENTS.md` and active `context/` docs resolve on disk |
| `CTX-005` | `error` | Blocks hardcoded machine-local paths (`/Users/...`, `/home/...`, `C:\Users\...`, `~/.claude/`) |
| `CTX-006` | `error` | Detects "zombie planning" (`status: draft` or `"no application code yet"`) when code directories exist in `active` mode |
| `CTX-007` | `error` | Verifies every path listed in `code_refs` exists on disk for `status: active` docs |
| `CTX-008` | `error` | Ensures `completed`/`archived` change packs (active or in `changes/archive/`) folded into `touches_canonical` (`target.updated_at >= change.updated_at`) |
| `CTX-009` | `error` | Requires non-empty `Default` and `If it fails` cells in `discussion/open-questions.md` tables |
| `CTX-010` | `error` | Blocks raster binaries (`.png`, `.jpg`, `.webp`, etc.) and oversized non-markdown dumps inside `context/` |
| `CTX-011` | `warn` / `error` | Enforces line budgets (`> 350` warn, `> 500` error) and total active canonical markdown budget (`<= 256 KB`, excluding `completed`/`superseded`/`archived`) |
| `CTX-012` | `warn` | Checks for root `AGENTS.md` linking to `context/index.md` |
| `CTX-013` | `warn` | Verifies `architecture/guardrails-and-nfr.md` covers all 6 mandatory security/residency/FinOps pillars |
| `CTX-014` | `warn` | Verifies active change `spec.md` declares Delta Spec headings (`ADDED`/`MODIFIED`/`REMOVED`) and flags unarchived `completed` packs in `context/changes/` |
| `CTX-015` | `warn` / `error` | Enforces single-backend SDD interop across `openspec`, `spec-kit`, `kiro`, and `beads`, blocking dual active trackers (`error`) and flagging undeclared/missing backend dirs or `AGENTS.md` references (`warn`) |
| `CTX-016` | `error` | Validates active change `plan.json` (`schemaVersion`, matching `changeSlug`, `tier`, `immutablePaths`, optional `budgetUsd`, `fallbackKinds`, `vcsMode`, per-unit remote `machine` & portable `remoteCwd`, DAG acyclicity in `dependsOn`, disjoint `ownedPaths` across concurrent `write` units, and existing `readRoute` targets) |
| `CTX-017` | `warn` | Detects git-aware semantic drift on active canonical docs whose `code_refs` exceeded configured diff thresholds since `verified_commit` (exempts canonical IDs in active change `touches_canonical`; disable with `--no-git-drift`) |

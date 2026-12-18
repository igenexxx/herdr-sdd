# OpenSpec Interop Mode (`change_backend: openspec`)

When a repository adopts **`@fission-ai/openspec`** (`openspec/specs/` + `openspec/changes/`) alongside `repo-context`, both tools complement each other **only if ownership is strictly partitioned** so there is never a dual change tracker.

## 1. Ownership Boundary (Zero Overlap)

| Layer | Owner | Files |
|---|---|---|
| **Architectural & Operational SSOT** | `repo-context` | `AGENTS.md`, `context/index.md`, `context/overview/*`, `context/architecture/*` (stack decisions, data contracts, guardrails & NFR, conventions), `context/design/ui-spec.md`, `context/discussion/open-questions.md`, `context/plan/roadmap.md`, `.evidence/` |
| **Product / Behavioral Specs & Feature Delivery** | `openspec` | `openspec/config.yaml`, `openspec/specs/`, `openspec/changes/`, `openspec/changes/archive/` |

## 2. Enabling Interop in a Repository

1. Declare `change_backend: openspec` in `context/index.md` frontmatter.
2. Reference `openspec/` from root `AGENTS.md` (e.g., under `Where to Read Next` and `Verification Commands` alongside `openspec validate --strict`).
3. Keep `context/changes/` free of active change packs (existing completed packs should be moved to `context/changes/archive/`).
4. Run `node ~/.agents/skills/repo-context/scripts/validate-context.mjs --repo . --strict` to verify `CTX-015` passes cleanly.

## 3. Combined Delivery Workflow

1. **Feature cycle in OpenSpec:** Run `/openspec` (`explore` -> `propose` -> `apply` -> `verify` -> `archive`) to implement the feature and merge behavioral deltas into `openspec/specs/`.
2. **Architectural sync in `repo-context` (only when impacted):** If the archived OpenSpec change modified system architecture, wire/DB contracts, security/FinOps guardrails, UI design specs, or `code_refs`, update the affected `context/architecture/*` or `context/design/*` docs and run `repo-context` `audit` (`validate-context.mjs --strict`).
3. **Never track the same feature in both `context/changes/` and `openspec/changes/`:** `CTX-015` fails with an `error` whenever both directories contain active changes simultaneously.

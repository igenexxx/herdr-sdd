# External Change Backend Interop (`openspec` | `spec-kit` | `kiro` | `beads`)

When a repository uses an external spec-driven or issue-driven tracker alongside `repo-context`, both tools coexist cleanly **only when ownership is partitioned** so there is never more than one active change tracker at a time (`CTX-015`).

## 1. Supported External Backends & Upstream Layouts

| `change_backend` | Root Dir | Active Item Sources | Ignored / Inactive Entries |
|---|---|---|---|
| **`openspec`** | `openspec/` | `openspec/changes/*` | `archive`, dotfiles (`.keep`), `README.md` |
| **`spec-kit`** | `.specify/` | `.specify/specs/*` and top-level `specs/*` (only when `.specify/` exists) | `archive`, dotfiles, `README.md` |
| **`kiro`** | `.kiro/specs/` | `.kiro/specs/*` | `archive`, dotfiles, `README.md` (`.kiro/steering/` or `.kiro/settings/` alone do not trigger) |
| **`beads`** | `.beads/` | Open/non-closed issues in `.beads/issues.jsonl` and active items in `.beads/issues/*` | `closed`/`done`/`completed`/`archived`/`tombstone`/`cancelled` JSONL rows, `archive`, dotfiles, `README.md` |

## 2. Ownership Boundary (Zero Overlap)

| Layer | Owner | Files |
|---|---|---|
| **Architectural & Operational SSOT** | `repo-context` | `AGENTS.md`, `context/index.md`, `context/overview/*`, `context/architecture/*` (stack decisions, data contracts, guardrails & NFR, conventions), `context/design/ui-spec.md`, `context/discussion/open-questions.md`, `context/plan/roadmap.md`, `.evidence/` |
| **Feature Specs / Active Issues** | Declared external backend | `openspec/`, `.specify/` (+ `specs/`), `.kiro/specs/`, or `.beads/` |

## 3. Enabling Interop in a Repository

1. Declare `change_backend: <openspec|spec-kit|kiro|beads>` in `context/index.md` frontmatter.
2. Reference the backend root directory (`openspec/`, `.specify/`, `.kiro/specs/`, or `.beads/`) in root `AGENTS.md`.
3. Keep `context/changes/` free of active change packs (move completed packs to `context/changes/archive/`).
4. Run `validate-context.mjs --repo . --mode active --strict` to confirm `CTX-015` passes with 0 errors and 0 warnings.

## 4. `CTX-015` Enforcement Rules

1. **Dual active trackers (`error`):** Fails if `context/changes/` and any external backend both have active items, or if two or more external backends have active items simultaneously.
2. **Declared backend conflict (`error`):** Fails if an active pack exists in `context/changes/` while an external `change_backend` is declared.
3. **Undeclared external directory (`warn`):** Warns when an external backend root dir exists without matching `change_backend` in `context/index.md`.
4. **Missing declared directory (`warn`):** Warns when `change_backend` names an external backend whose root dir does not exist.
5. **Missing `AGENTS.md` reference (`warn`):** Warns when root `AGENTS.md` omits reference to the declared external backend directory.

## 5. Combined Delivery Workflow

1. **Deliver in the declared backend:** Propose, implement, verify, and close/archive features in OpenSpec, Spec Kit, Kiro, or Beads.
2. **Sync architecture in `repo-context` (only when impacted):** When a feature alters architecture, contracts, guardrails, UI specs, or `code_refs`, update affected `context/` docs (advancing `updated_at` and `verified_commit`) and run `validate-context.mjs --repo . --mode active --strict`.

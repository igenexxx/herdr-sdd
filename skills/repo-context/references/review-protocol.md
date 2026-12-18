# Integration with EGM (Required) & Optional Memory / Graph MCPs

## 1. Pre-Build Spec Critique — `egm` (Required Dependency)
Install the open-source [`egm` (Elephant-Goldfish Model)](https://github.com/google/elephant-goldfish-model) plugin for your harness:
- **Claude Code:** `claude plugin marketplace add google/elephant-goldfish-model && claude plugin install egm@egm`
- **Antigravity CLI:** `agy plugin install https://github.com/google/elephant-goldfish-model`
- **Codex CLI:** `codex plugin marketplace add google/elephant-goldfish-model && codex plugin add egm@egm`

Before launching a multi-unit build from `context/`, run fresh-context Goldfish critique using either:
1. **Direct parallel Goldfish reviewers:** `egm-design` (scalability, blast radius, FinOps), `egm-implementation-readiness` (zero ambiguity in `spec.md`, `open-questions.md`, `gates.md`), and `egm-zoom-out` (eliminates over-engineering and YAGNI bloat).
2. **Cross-tab interactive `/egm:egm-review` / `/egm:egm-review-loop` via `herdr-orchestrate`:** when running inside Herdr, launch `egm` in a dedicated `spec:egm` tab (since `egm` skills declare `disable-model-invocation: true`) and let Team Lead autonomously answer `egm`'s TUI/chat checkpoints via `herdr agent send-keys` and `herdr agent prompt` (see `herdr-orchestrate` §3.1).

## 2. Brownfield Discovery — `codebase-memory-mcp` (Optional, When Installed)
When `codebase-memory-mcp` is available, use it before writing or auditing specs (otherwise fall back to standard read-only file/grep search):
- Run `get_architecture` and `search_graph` to map modules, entry points, and handlers.
- Run `check_index_coverage` on candidate paths before making negative claims about missing features.
- Populate `code_refs` in frontmatter with real verified paths so `CTX-007` prevents drift.

## 3. Long-Term Memory — `agent-memory` (Optional, When Installed)
When `agent-memory` is available (otherwise rely on `context/` ADRs and `.orchestrator/decisions.md`):
- Before `init` or `change`: call `memory_recall` for project/user architectural rules and past footshots.
- After `fold`: call `memory_store` for newly verified architectural decisions, measured spike limits, or reversal triggers.

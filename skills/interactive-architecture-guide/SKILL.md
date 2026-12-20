---
name: interactive-architecture-guide
description: >-
  Builds interactive, animated SVG cloud and system architecture guides with classic vector service icons,
  step-by-step glowing node and edge packet animations, deep per-step engineering narratives (what happens,
  why it matters, exact runtime and IaC/CDK file paths, production gotchas, real wire payloads), clickable
  service inspectors, and full scenario storyboards. Enforces explicit language selection (defaulting to English
  when unspecified) and zero-server single-file index.html delivery (splitting into multi-file JSON datasets
  served via `npx -y http-server` when large). Trigger whenever asked to build an interactive architecture guide,
  animated AWS/cloud/system diagram, step-by-step architecture walkthrough, or visual codebase explorer.
license: MIT
compatibility: "Requires Node.js 20+ (ESM stdlib only) for validation; generated single-file guides open offline in modern browsers."
metadata:
  author: igenexxx
  version: "2.0.0"
---

# Interactive Architecture Guide Skill

Create code-verified, animated vector SVG architecture guides that engineers can explore step by step, click any service icon to inspect real files and IAM/IaC contracts, and launch with zero setup.

## 1. Language Resolution (Hard Rule #1)

Always determine the **target language of the guide** before writing any HTML, SVG labels, or scenario text:

| User Request Signal | Guide Language (`<html lang="...">`) | Rule |
|---|---|---|
| User explicitly names a guide language (e.g. *"in Russian"*, *"на русском"*, *"en español"*, `--lang de`) | Requested BCP-47 code (`ru`, `es`, `de`, ...) | Localize all UI chrome, tabs, diagram callouts, step narratives, inspector copy, and README launch instructions consistently. |
| User does **not** explicitly specify a guide language (even if the chat prompt itself is written in Russian or another non-English language) | **`en` (English — mandatory default)** | Never silently infer guide language from the chat language. Default to crisp technical English (`<html lang="en">`). |

Keep code identifiers, file paths, cloud service proper nouns (`Amazon Bedrock`, `AWS Lambda`, `Amazon S3 Vectors`), SDK commands, and CLI commands in canonical technical form across all languages.

## 2. Delivery Topology Dispatch (`single-file` vs `multi-file`)

Choose the simplest topology that fits the dataset size:

| Mode | When to Use | Layout & Entrypoint | Launch Command | Hard Technical Rules |
|---|---|---|---|---|
| **`single-file` (Default / Preferred)** | `<= 220 KB` total HTML+SVG+data, `<= ~6` scenarios, `<= 35` steps | Self-contained `guide/index.html` (or `guide/<slug>.html`) | Double-click or `open guide/index.html` (**zero web server**, `file://` protocol) | **Zero** external CDN `<script>`/`<link>`, zero `fetch()`, zero `<script type="module" src="./...">`, zero external `<use href="other.svg#id">`. Store graph data (`nodes`, `edges`, `scenarios`) in `<script type="application/json" id="guide-data">` parsed via `JSON.parse()` (never raw `</script` inside JSON strings), alongside inline CSS, inline SVG `<defs>`, and inline classic `<script>`. |
| **`multi-file` (Large Data Split)** | `> 220 KB`, `> 35` steps, or many rich datasets / code snapshots | `guide/index.html`, `guide/styles.css`, `guide/app.mjs`, `guide/data/manifest.json`, `guide/data/scenarios/<id>.json` | `npx -y http-server guide -p 8080 -c-1 -o` (add `guide:serve` in `package.json` / `Taskfile.yml`) | **Mandatory `file:` Protocol Guard Banner:** if `window.location.protocol === 'file:'`, render a clear copy-pasteable banner with `npx -y http-server guide -p 8080 -c-1 -o` instead of failing with a blank page. |

## 3. Hard Invariants (Never Violate)

1. **English default unless explicitly overridden:** Verify `<html lang="...">` matches `--lang` (default `en`).
2. **Classic vector SVG with authentic service icons:** Render a classic cloud/system architecture diagram (`<svg viewBox="0 0 1480 900">`) with crisp `64x64` vector icon tiles in `<defs>`, cloud/region/VPC/tier boundaries, and rounded orthogonal connectors. **Never** use experimental `html-in-canvas` (`drawElementImage`, `content="drawable"`) — disallowing it preserves cross-browser (`Safari`/`Firefox`) and offline `file://` portability — or box-only abstract swimlanes.
3. **Animated active services & edges:** Highlight active nodes with a pulsing halo and numbered execution-order badges (`1`, `2`, ...); animate active orthogonal edges with flowing dashes, directional arrowheads, glowing travelling packet orbs (`SVGGeometryElement.prototype.getPointAtLength()`), and a floating protocol callout pill.
4. **5-part verified engineering narrative per step:** Every step MUST include:
   - `what` — concrete runtime mechanics (caller -> callee, protocol, behavior)
   - `why` — architectural rationale and problem solved
   - `runtimeCode` & `iacOrConfigCode` (canonical; legacy `cdkCode` alias is still accepted) — **verified** repository file paths and symbols (never invent paths)
   - `gotcha` — production invariant, limit, IAM quirk, or failure protection
   - `payload` — realistic wire frame, SDK command, policy, or state snippet
5. **Accessibility, theming & battery hygiene:**
   - `<meta name="color-scheme" content="light dark">` + Light/Dark/Auto theme toggle (`light-dark()` or `data-theme` CSS custom properties).
   - Minimum `12px` text everywhere, including every SVG `<text>` (`font-size >= 12`).
   - Accessible `role="tablist"` / `role="tab"` (`aria-selected` + 3px underline) and `role="tabpanel"` (`hidden="until-found"` + `beforematch`).
   - Respect `prefers-reduced-motion: reduce` and pause `requestAnimationFrame` off-screen via `content-visibility: auto` + `contentvisibilityautostatechange` (with `IntersectionObserver` and `visibilitychange` fallbacks).
6. **Antigravity dual-output compatibility:** When running inside Antigravity and also presenting a standalone Generative UI artifact copy, remove `:root` color overrides in the artifact copy (relying on host CSS variables per `generative_ui`) while keeping full self-contained local CSS variables in the workspace `guide/index.html`.

## 4. Step-by-Step Execution Workflow

1. **Resolve language & mode:** Apply Section 1 (default `en`) and Section 2 (prefer `single-file` unless data size justifies `multi-file`).
2. **Discover verified architecture facts:** Inspect the repository using `codebase-memory-mcp` (`get_architecture`, `search_graph`, `check_index_coverage`), IaC stacks/constructs, and entrypoints so every node, edge, IAM rule, and cited file path is 100% real.
3. **Design or compile a non-overlapping SVG layout:** Either copy icon symbols from [templates/svg-aws-icons-defs.svg](templates/svg-aws-icons-defs.svg) onto a tiered grid per [references/architecture-and-animation-spec.md](references/architecture-and-animation-spec.md), **or** compile a D2 (`.d2`), LikeC4 (`.c4`/`.likec4`), or JSON graph model (`.json`) directly into a zero-overlap offline `single-file` HTML guide via `scripts/layout-guide.mjs` (zero-dep `builtin` orthogonal layout or optional compile-time `ELK.js` via `--elk-module` / `HERDR_ELK_MODULE` with recursive LCA edge translation).
4. **Build the guide:**
   - For `single-file`: start from [templates/single-file-starter.html](templates/single-file-starter.html) (or emit via `scripts/layout-guide.mjs --out guide/index.html`), populate `<script type="application/json" id="guide-data">` (`nodes`, `edges`, `scenarios`, using `iacOrConfigCode` or legacy `cdkCode`), optional feature-flag toggles, and localized `UI_STRINGS`, and write `guide/index.html`. MCP hosts supporting `io.modelcontextprotocol/ui` can also render any repo-contained single-file guide inside chat via `herdr-sdd-mcp` tool `sdd_architecture_guide` (`ui://herdr-sdd/architecture-guide`).
   - For `multi-file`: split scenarios into `guide/data/manifest.json` + `guide/data/scenarios/*.json` and wire [templates/multi-file-loader.mjs](templates/multi-file-loader.mjs) with the `file:` guard banner.
5. **Wire launch ergonomics:** Update `guide/README.md` and add a convenient command in `Taskfile.yml` or `package.json` (`open guide/index.html` for `single-file`, or `npx -y http-server guide -p 8080 -c-1 -o` for `multi-file`).
6. **Run the deterministic validator** (Section 5) and fix every reported error before replying.

## 5. Compile-Time Layout & Deterministic Validator Commands

```bash
# Replace <GUIDE_SKILL_DIR> with the directory containing this SKILL.md (e.g. ~/.agents/skills/interactive-architecture-guide)
# Compile D2 (.d2), LikeC4 (.c4/.likec4), or JSON (.json) into an offline single-file HTML guide
node <GUIDE_SKILL_DIR>/scripts/layout-guide.mjs \
  --input architecture.d2 --engine auto --direction RIGHT --lang en --out guide/index.html
# Optional external ELK.js layout (compile-time only; never bundled into core deps or output HTML):
node <GUIDE_SKILL_DIR>/scripts/layout-guide.mjs \
  --input architecture.c4 --engine elk --elk-module /path/to/elkjs/lib/elk.bundled.js --out guide/index.html

# Default English single-file guide with repo code-path verification
node <GUIDE_SKILL_DIR>/scripts/validate-guide.mjs \
  --entry guide/index.html --repo .

# Explicit non-English guide (e.g. Russian)
node <GUIDE_SKILL_DIR>/scripts/validate-guide.mjs \
  --entry guide/architecture.html --lang ru --repo .

# Multi-file guide with manifest + scenario JSON verification (strict JSON output)
node <GUIDE_SKILL_DIR>/scripts/validate-guide.mjs \
  --entry guide/index.html --mode multi-file --lang en --repo . --strict --json
```

Reference material & starter assets:
- Layout grid, animation engine, data schemas, and multi-file split guide: [references/architecture-and-animation-spec.md](references/architecture-and-animation-spec.md)
- Reusable 22-icon vector AWS `<defs>` library: [templates/svg-aws-icons-defs.svg](templates/svg-aws-icons-defs.svg)
- Zero-server English single-file starter: [templates/single-file-starter.html](templates/single-file-starter.html)
- Multi-file loader with `file://` `npx http-server` guard: [templates/multi-file-loader.mjs](templates/multi-file-loader.mjs)
- Externalized validator rules: [config/validator-rules.json](config/validator-rules.json)

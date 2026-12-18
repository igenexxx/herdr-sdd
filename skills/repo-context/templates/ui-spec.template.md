---
id: design/ui-spec
title: UI & Design System Specification
kind: canonical
status: draft
design_backend: "{{DESIGN_BACKEND}}"
owns:
  - ui-screens
  - design-tokens
code_refs: []
platform_refs: []
updated_at: "{{DATE}}"
---

# UI & Design System Specification

[<- Context Index](../index.md)

## 1. Design Backend & Upstream References
- **Active backend:** `{{DESIGN_BACKEND}}` (`claude-design` in Claude Code | `google-stitch` in Antigravity | `none`)
- **Upstream project / artifact:** {{UPSTREAM_ARTIFACT_URL_OR_STITCH_PROJECT_ID}}
- **Design system reference:** {{DESIGN_SYSTEM_URL_OR_STITCH_ASSET_ID}}
- **Local sources:** `context/design/tokens.json`{{OPTIONAL_STITCH_DESIGN_MD}}

## 2. Token Pipeline (Zero Literals)
- **Source of truth:** `context/design/tokens.json` (plus `.stitch/DESIGN.md` when using `google-stitch`).
- **Generated outputs:** CSS custom properties and Tailwind theme (`npm run build:tokens` or equivalent).
- **Enforcement:** Zero literal hex colors, px sizes, radii, or durations in component code.

## 3. Screen & State Matrix

Every screen must be approved in both `day` and `night` themes, at desktop and mobile widths, with explicit `empty`, `loading`, `error`, and `filled` states before implementation.

| Screen | Route | Artboard / Stitch Screen ID | Themes (`day/night`) | Mobile | States (`empty/loading/error/filled`) |
|---|---|---|---|---|---|
| {{SCREEN_NAME}} | `{{ROUTE_PATH}}` | `{{SCREEN_OR_ARTBOARD_ID}}` | Yes | Yes | Yes |

## 4. Visual Parity Gate & Approved Deltas
- **Comparison evidence (gitignored):** `.evidence/design/`
- **Intentional deltas from upstream mockups:** None recorded yet.

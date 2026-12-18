# Dual Design-First Backends: Claude Design vs Google Stitch

Every UI project follows the same Design-First contract regardless of whether the developer runs in **Claude Code** or **Google Antigravity**. Only the upstream visual tool changes.

## 1. Runtime Auto-Detection Rule

Select the active backend automatically from the current agent environment unless `context/design/ui-spec.md` explicitly overrides `design_backend`:

| Environment | Available Capabilities | Selected `design_backend` |
|---|---|---|
| **Claude Code** | `Artifact` tool (`intent: "design"` / type `Design System`) | `claude-design` |
| **Google Antigravity** | `stitch` MCP tools (`create_project`, `generate_screen_from_text`, `create_design_system_from_design_md`) + `stitch::*` skills | `google-stitch` |
| Non-UI repo (CLI / API / worker) | No frontend UI | `none` |

If `ui-spec.md` already specifies `claude-design` or `google-stitch` in a cross-environment repo, keep working against the shared repo artifacts (`tokens.json`, `.stitch/DESIGN.md`, saved screen HTML) using the current runtime's backend for new visual iterations (see §4).

## 2. 1:1 Workflow Equivalence (5 Shared Stages)

| Stage | Shared Repo Output | Claude Code (`claude-design`) | Google Antigravity (`google-stitch`) |
|---|---|---|---|
| **1. Design System & Tokens SSOT** | `context/design/tokens.json` -> generated CSS vars / Tailwind theme / TS constants (zero literal colors, px, radii, durations in app code) | Create/read `Artifact` type `Design System` (`action: "quickstart"` or `read` from `project/*`); mirror tokens into `context/design/tokens.json` | Synthesize `.stitch/DESIGN.md` via `design-md` / `taste-design`; register in Stitch via `stitch::manage-design-system` (`upload_design_md` + `create_design_system_from_design_md` **after user confirmation**); record `projectId` and `assetId` in `ui-spec.md` and mirror values into `context/design/tokens.json` |
| **2. Design Screens Before Code** | Approved `context/design/ui-spec.md` covering desktop + mobile widths, `day` + `night` themes, and states (`empty`, `loading`, `error`, `filled`) | Create/update `Artifact` type `Design` (`intent: "design"`) artboards for all screens and states; iterate until user approves | Run `stitch::generate-design`: `list_projects` / `create_project` -> enhance layout-only prompt (never duplicate hex/fonts when a Stitch design system is attached) -> `generate_screen_from_text` / `edit_screens` / `generate_variants` -> `apply_design_system`; iterate until user approves |
| **3. Repo Persistence Without Bloat** | `context/design/ui-spec.md`, `context/design/tokens.json`, compact screen sources (`<= 50 KB` each); full-size PNGs & oversized HTML in `.evidence/design/` | Save artboard metadata/sources (`canvas.json`, compact `.dc.html` `<= 50 KB`) in `context/design/screens/`; put exported PNG screenshots in `.evidence/design/` | Save `design-manifest.json` (Stitch `projectId`, `assetId`, `screenId` map) and compact `.stitch.html` (`<= 50 KB`) in `context/design/screens/`; download full PNG renders (`get_screen` `screenshot.downloadUrl`) and oversized HTML snapshots to `.evidence/design/` so `CTX-010` stays clean |
| **4. Token-Strict Implementation** | UI components built strictly from generated token classes and shared primitives | Read approved `.dc.html` artboards (`Artifact read`) and implement components against generated CSS/Tailwind tokens | Optionally scaffold with `stitch::react-components`, then map every style onto generated tokens from `context/design/tokens.json` |
| **5. Visual Parity Gate** | Live app verified in `day`, `night`, and mobile width; deltas recorded in `ui-spec.md` | Screenshot running app (Chrome extension / Playwright) side-by-side with `Design` artboards; fix diffs | Use `browser` subagent or Chrome DevTools MCP (`chrome-devtools` skill) to capture running screens and compare against `.evidence/design/*.png`; fix diffs |

## 3. Mandatory Safeguards

- **Confirmation Gate (Stitch):** Per `stitch::manage-design-system`, pause and present the design system summary (name, palette, typography, roundness) for explicit user approval before uploading `.stitch/DESIGN.md` to Stitch.
- **No Token Duplication in Stitch Prompts:** Once a Stitch design system is attached to a project, generation prompts in `stitch::generate-design` must describe layout, hierarchy, and content only — never inject raw hex codes or font overrides.
- **Evidence Isolation (`CTX-010`):** Never commit `.png`, `.jpg`, `.webp`, or `> 50 KB` HTML snapshots inside `context/design/`. Always store visual comparison renders in `.evidence/design/`.

## 4. Cross-Environment Handover

- **Claude Design -> Google Stitch:** Run `stitch::extract-design-md` on existing frontend code or `context/design/tokens.json` + `.dc.html` artboards to generate `.stitch/DESIGN.md`, upload via `stitch::upload-to-stitch` / `stitch::manage-design-system`, and record the new Stitch IDs in `context/design/ui-spec.md`.
- **Google Stitch -> Claude Code:** Keep `context/design/tokens.json`, `.stitch/DESIGN.md`, and screen specs in `context/design/ui-spec.md` synchronized; in Claude Code, import `tokens.json` and saved screen sources into a `Design` / `Design System` artifact if further visual editing is needed in Claude Code.

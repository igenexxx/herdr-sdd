# Architecture, Layout & Animation Specification

Reference guide for `interactive-architecture-guide`. Keep `SKILL.md` lean and read this file when designing a new interactive architecture guide.

## 1. Non-Overlapping SVG Grid Layout (`viewBox="0 0 1480 900"`)

- **Why standard vector SVG (and never HTML-in-Canvas):** Guides MUST use standard animated vector SVG rather than HTML-in-Canvas APIs (`html-in-canvas`, `drawElementImage`, `content="drawable"`). Standard SVG guarantees crisp scaling, full cross-browser compatibility (Safari, Firefox, and Chromium), and reliable offline `file://` portability with zero runtime polyfills.
- **Icon tile size:** `64x64` (`rx="10"`), positioned by top-left `(x, y)` with centered labels directly below (`y + 83` title at `font-size="13"` bold, `y + 100` subtitle at `font-size="12"`).
- **Minimum spacing:** `>= 180px` horizontal center-to-center and `>= 190px` vertical center-to-center between icon tiles so labels never collide.
- **Boundary hierarchy:**
  1. External actors column on the left (`x = 68`), outside the cloud boundary.
  2. Outer Cloud box (`x="244" y="20" width="1216" height="860"`) with dark `#232F3E` header tag (`AWS Cloud`, `GCP`, `Kubernetes Cluster`, etc.).
  3. Inner dashed Region / Environment boundary (`x="264" y="60" width="1176" height="802"`).
  4. Up to 4 horizontal tiers with `24-30px` routing corridors between boxes (`y = 260`, `y = 486`, `y = 688`) and vertical corridors (`x = 205`, `x = 670`, `x = 890`).

## 2. Rounded Orthogonal Connectors & 60fps Packet Animation

- Define each edge as an explicit array of orthogonal waypoints `pts: [[x0, y0], [x1, y1], ...]` routed through corridors so lines never cut across unrelated icons.
- Render rounded corners via `buildRoundedOrthoPath(pts, radius = 10)` (`M ... L ... Q ... L ...`).
- Animate active edges with:
  1. Glowing active stroke (`stroke-width: 3.6`, `stroke-dasharray: 10 7`, `@keyframes edgeFlow`).
  2. Distinct warning color (`var(--warning)`) + `arr-retry` arrowhead for retry / compensation / fallback arcs (`isRetry: true`).
  3. Two `<circle class="packet-orb">` elements updated in `requestAnimationFrame` via `pathEl.getPointAtLength(t * totalLength)` at offsets `t` and `(t + 0.5) % 1`.
  4. A centered protocol callout pill at `pathEl.getPointAtLength(totalLength * 0.5)`.
- Pause animation automatically when hidden or off-screen:
  - Apply `content-visibility: auto; contain-intrinsic-size: auto none auto 640px;` on the diagram wrapper.
  - Listen to `contentvisibilityautostatechange` (fallback to `IntersectionObserver` if unsupported), `document.visibilitychange`, tab switches, and `prefers-reduced-motion: reduce`.

## 3. Canonical Data Contract (`#guide-data` JSON Island)

In `single-file` mode, embed all graph and scenario data inside a dedicated JSON data island (`<script type="application/json" id="guide-data">...</script>`) and load it from the inline classic `<script>` via `JSON.parse(document.getElementById('guide-data').textContent)`.

- **Validator safety rules (`GDE-005`):**
  - `#guide-data` is parsed strictly with `JSON.parse()` (never evaluated as executable JS) and excluded from executable `inlineScripts` so narratives mentioning `fetch()` never trigger `GDE-003`.
  - Raw `</script` sequences inside JSON strings are rejected; escape them as `<\/script` or `\u003c/script`.
  - Canonical root keys are lowercase `nodes`, `edges`, and `scenarios` (uppercase `NODES`, `EDGES`, `SCENARIOS` are normalized automatically).
  - Canonical step IaC/config field is `iacOrConfigCode` (works for CDK, Terraform, Kubernetes, GitHub Actions, Docker, or shell config); legacy `cdkCode` remains accepted as a backward-compatible alias in `GDE-005`, `GDE-006`, and the starter renderer (`step.iacOrConfigCode ?? step.cdkCode`).

```html
<script type="application/json" id="guide-data">
{
  "nodes": [
    {
      "id": "api_fn",
      "x": 340,
      "y": 318,
      "icon": "icon-lambda",
      "color": "#ED7100",
      "title": "API Lambda",
      "sub": "Node 24 • Express 5",
      "wave": "Core",
      "flag": "optionalKey",
      "why": "Why this service was chosen over alternatives.",
      "iacOrConfig": "infra/src/constructs/api.construct.ts",
      "code": "apps/api/src/app.ts",
      "sec": "IAM least privilege, auth, encryption, and SSM contract."
    }
  ],
  "edges": [
    {
      "id": "e_spa_api",
      "from": "spa",
      "to": "api_fn",
      "color": "#ED7100",
      "flag": "optionalKey",
      "isRetry": false,
      "pts": [[132, 374], [260, 374], [260, 350], [336, 350]]
    }
  ],
  "scenarios": [
    {
      "id": "main-request",
      "name": "1. End-to-End Request Flow — 4 steps",
      "steps": [
        {
          "stage": "Stage 1: Ingress & Auth",
          "title": "JWT verification and tenant scoping",
          "metric": "~20 ms • Edge",
          "nodes": ["spa", "api_fn"],
          "edges": ["e_spa_api"],
          "edgeLabel": "POST /api/run",
          "what": "Concrete step-by-step runtime behavior.",
          "why": "Architectural rationale and problem solved.",
          "runtimeCode": "apps/api/src/routes/run.ts (handleRun)",
          "iacOrConfigCode": "infra/src/constructs/api.construct.ts",
          "gotcha": "Production invariant, limit, or failure safeguard.",
          "payload": "POST /api/run\n{ \"threadId\": \"t-1\" }"
        }
      ]
    }
  ]
}
</script>
```

## 4. Localization Pattern (`UI_STRINGS`)

Default language is **English (`en`)** unless the user explicitly names another target language. Keep all UI labels in a single `UI_STRINGS` object so switching languages never leaves mixed-language buttons or headings:
- `en` (default): `Scenario`, `Reset`, `Prev`, `Play`, `Pause`, `Next`, `No dimming`, `1. What happens on this step`, `2. Why it matters`, `3. Code & Infrastructure`, `4. Invariants & Gotchas`, `5. Real Wire Payload`, `Selected Service Inspector`, `Full Scenario Walkthrough`.
- `ru` (when explicitly requested): `Сценарий`, `В начало`, `Шаг`, `Авто-плей`, `Пауза`, `Без затемнения`, `1. Что конкретно происходит`, `2. Для чего это нужно`, `3. Какие файлы в коде за это отвечают`, `4. Инвариант и подводные камни`, `5. Реальный Payload`.

## 5. Multi-File Split Architecture (`> 220 KB` or `> 35` Steps)

When the guide dataset grows too large for a single HTML file, split cleanly:

```text
guide/
├── index.html                    # Shell + SVG canvas + <div id="fileProtocolBanner" hidden>
├── styles.css                    # Local light/dark CSS tokens (zero CDN)
├── app.mjs                       # Imports multi-file-loader.mjs and mounts renderer
├── README.md                     # Launch instructions (`npx -y http-server ...`)
└── data/
    ├── manifest.json             # { lang, title, flags, nodes, edges, scenarios: [{ id, name, file }] }
    └── scenarios/
        ├── 01-main-flow.json     # Full step array for scenario 1
        └── 02-async-flow.json    # Loaded lazily on selection & cached in Map
```

### Mandatory `file://` Guard & Launch Commands

- Inside `guide/index.html` / `guide/app.mjs`, immediately check `window.location.protocol === 'file:'` and reveal a high-contrast banner showing:
  ```bash
  npx -y http-server guide -p 8080 -c-1 -o
  ```
- Wire convenience scripts in the target repo:
  - `Taskfile.yml`:
    ```yaml
    guide:serve:
      desc: Serve multi-file interactive architecture guide locally
      cmds:
        - npx -y http-server guide -p 8080 -c-1 -o
    ```
  - `package.json`: `"guide:serve": "npx -y http-server guide -p 8080 -c-1 -o"`

## 6. Antigravity Generative UI Dual-Output Note

When running inside Antigravity and the user wants an immediate artifact preview in addition to the repo file:
- **Repo file (`guide/index.html`):** 100% self-contained local CSS with `:root` + `data-theme="auto|light|dark"` and zero external CDN scripts.
- **Artifact copy (`<appDataDir>/brain/<conversation-id>/<name>.html`):** Strip `:root` color overrides and rely on Antigravity host semantic CSS custom properties (`--background`, `--card`, `--content`, `--foreground`, `--muted-foreground`, `--border`, `--primary`, `--primary-foreground`, `--success`, `--warning`, `--code-foreground`), `font-size >= 12px`, and `UserFacing: true, RequestFeedback: false`.

# Interactive Architecture Guide Skill

Cross-agent skill (`~/.agents/skills/interactive-architecture-guide`) and zero-dependency Node.js validator for building **classic, animated SVG architecture guides** backed by verified repository code paths.

## Core Principles

1. **English by default (`lang="en"`):** Unless the user explicitly specifies a language for the guide (for example *"in Russian"*, *"на русском"*, *"in Spanish"*), the generated guide is written in English — even when the user's chat prompt is in another language.
2. **Zero-server `index.html` first (`file://`):** Small and medium guides (`<= 220 KB`, `<= 35` steps) are emitted as a single, self-contained `guide/index.html` with inline CSS, inline SVG `<defs>`, and classic `<script>` so anyone can double-click or run `open guide/index.html` with no web server and no internet connection.
3. **Automatic `multi-file` split when large:** Larger guides (`> 220 KB` or `> 35` steps) split scenarios into `guide/data/manifest.json` and `guide/data/scenarios/*.json`, include a friendly `file://` guard banner, and launch via:
   ```bash
   npx -y http-server guide -p 8080 -c-1 -o
   ```
4. **Classic Vector SVG (Never Experimental `html-in-canvas`):** Uses `64x64` vector service icons, cloud/VPC/tier boundaries, rounded orthogonal connectors, pulsing active-node badges, `getPointAtLength()` travelling packet orbs, and `content-visibility: auto` off-screen animation pausing.
5. **Code-Verified Step Explanations:** Every step documents **What happens**, **Why it matters**, **Exact Runtime + IaC/CDK files**, **Production Gotchas**, and **Real Wire Payload** — checked against the target repository via `--repo`.

## Package Layout

```text
interactive-architecture-guide/
├── SKILL.md                                     # Agent runbook & invariants
├── README.md                                    # Human documentation
├── package.json                                 # ESM package + node:test script
├── config/
│   └── validator-rules.json                     # Externalized thresholds & rules
├── references/
│   └── architecture-and-animation-spec.md       # Grid math, schemas, animation & split spec
├── templates/
│   ├── svg-aws-icons-defs.svg                   # 22 reusable 64x64 vector AWS & client icons
│   ├── single-file-starter.html                 # Default English zero-server starter
│   └── multi-file-loader.mjs                    # Multi-file loader + file:// server banner
└── scripts/
    ├── validate-guide.mjs                       # Deterministic CLI validator
    ├── validate-guide.test.mjs                  # node:test unit suite
    └── lib/
        ├── config-loader.mjs
        ├── errors.mjs
        ├── parser.mjs
        └── rules.mjs
```

## Running the Validator & Tests

```bash
# Run skill unit tests
npm test

# Validate a default English single-file guide against a repo
node scripts/validate-guide.mjs --entry /path/to/repo/guide/index.html --repo /path/to/repo

# Validate an explicitly localized guide (e.g. Russian)
node scripts/validate-guide.mjs --entry /path/to/repo/guide/architecture.html --lang ru --repo /path/to/repo

# Validate a multi-file guide in strict JSON mode
node scripts/validate-guide.mjs --entry /path/to/repo/guide/index.html --mode multi-file --lang en --repo /path/to/repo --strict --json
```

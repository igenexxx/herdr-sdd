# Практическое руководство: связка `repo-context` + `herdr-orchestrate` + `herdr-hud` (`v2.0.0`)

> Полное руководство по эксплуатации автономного Spec-Driven SDLC-конвейера поверх [Herdr `0.9.5+`](https://herdr.dev) — от 10-минутных задач с живым верхним HUD на Protocol 22 сокете до многодневных марафонов с локальным OTLP FinOps-коллектором и бюджетным предохранителем, кросс-провайдерным `429`-failover, подключаемыми воркспейсами Git / Jujutsu (`jj`), удалёнными SSH-воркерами (`herdr --machine`), тонким локальным MCP-сервером `herdr-sdd-mcp` (MCP Tasks, §7 Elicitation и оффлайн MCP Apps), компилятором диаграмм Visual 2.0 (`layout-guide.mjs` для D2/LikeC4/JSON + `ELK.js`), мультибэкенд-интеропом `repo-context` (`CTX-015`/`CTX-017`), Safety 2.0 `PreToolUse`-хуками, OS-песочницей, нативным плагином Herdr и 24-харнес диагностикой `herdr-sdd-doctor`.

---

## 1. Философия и архитектура связки

Вся система разделена на **пять чётких слоёв ответственности**, чтобы ни один инструмент не превращался в монолит, а длинные прогоны (4–48 часов) не деградировали от переполнения контекста, квот, небезопасных команд и merge-конфликтов:

```text
┌─────────────────────────────────────────────────────────────────────────────┐
│ 1. НАМЕРЕНИЕ, ИНТЕРОП И СЕМАНТИЧЕСКИЙ ДРЕЙФ — repo-context                  │
│    • AGENTS.md + канонический context/ + change-пак + plan.json (dependsOn, │
│      disjoint ownedPaths, budgetUsd, fallbackKinds, vcsMode, machine/cwd)   │
│    • validate-context.mjs (CTX-001..CTX-017): интероп OpenSpec / Spec Kit / │
│      Kiro / Beads (CTX-015) и git-дрейф code_refs (CTX-017, --no-git-drift) │
└────────────────────────────────────┬────────────────────────────────────────┘
                                     ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│ 2. ИСПОЛНЕНИЕ, FAILOVER, GIT/JJ VCS, REMOTE & SAFETY 2.0 — herdr-orchestrate│
│    • Лид в главной вкладке ($HERDR_PANE_ID, 80% снизу, 100% ширины)         │
│    • orch-guard.py init-worktree (--vcs-mode auto|git|jj), probe-machines / │
│      remote-plan --dry-run (herdr --machine + allowlist), PreToolUse + bwrap│
│    • Кросс-провайдерный 429 failover (resolve-models --blocked-kind,        │
│      blockedKinds[], unit.failover), vcs-rollback, flock events & verify    │
└────────────────────────────────────┬────────────────────────────────────────┘
                                     ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│ 3. НАБЛЮДЕНИЕ, FINOPS И ВЫЖИВАНИЕ ($0 LLM-токенов) — herdr-hud              │
│    • Protocol 22 AF_UNIX сокет herdr.sock + верхняя полоса + сайдбар        │
│    • herdr-hud otlp (127.0.0.1 /v1/metrics,/v1/traces): finops.json +       │
│      PII-очищенный 0o600 otel-traces.jsonl + бейджи $X.XX/$Y.YY, @<machine> │
│    • herdr-hud watch: бюджетный breaker (budget_override_usd), воркер 429   │
│      quota_failover с ретраем занятого Лида (↻ FAILOVER), cooldown и stall  │
└────────────────────────────────────┬────────────────────────────────────────┘
                                     ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│ 4. ЛОКАЛЬНЫЙ MCP-СЕРВЕР, НАТИВНЫЙ ПЛАГИН И ДИАГНОСТИКА — mcp_server + doctor│
│    • herdr-sdd-mcp (stdio + 127.0.0.1 Streamable HTTP /mcp): 7 тулов, MCP   │
│      Tasks, §7 Elicitation (sdd_request_approval), оффлайн MCP Apps         │
│    • herdr-plugin.toml (5 действий, 2 панели, 2 link-хендлера) + doctor     │
│      (24 харнеса, bwrap/Seatbelt, jj, OTLP, prereqs.mcp и remote machines)  │
└────────────────────────────────────┬────────────────────────────────────────┘
                                     ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│ 5. ВИЗУАЛЬНАЯ ДОКУМЕНТАЦИЯ VISUAL 2.0 — interactive-architecture-guide      │
│    • layout-guide.mjs (D2/LikeC4/JSON -> builtin ортогональный или ELK.js   │
│      с LCA-трансляцией) -> оффлайн guide/index.html под validate-guide.mjs  │
└─────────────────────────────────────────────────────────────────────────────┘
```

### Когда и что использовать

| Задача | Инструменты | Тир / Режим | Почему именно так |
|---|---|---|---|
| Быстрый рефакторинг, миграция 30 файлов, бенчмарк, поиск бага | Только **`herdr-hud`** | Top HUD + свой `render.py` | Ноль SDLC-церемонии, 100% ширины чата, кастомная живая метрика с диска (`rg`, `pytest`, `git diff`) за `$0` токенов. |
| Небольшая задача на `5–25 мин` (`1–2` юнита) | **`herdr-orchestrate`** (автоматически поднимет `herdr-hud`) | **Tier S (fast path)** | Без паузы на Charter, без `egm` и `plan.json` — сразу `1–2` реальных таба Herdr (`dev → qa/rev → squash-merge`). При росте скоупа до `3+` юнитов сам повышается до `Tier M`. |
| Фича/рефакторинг на `30м–2ч` (`3–6` юнитов), меняющая API/схемы | **`herdr-orchestrate`** (сам вызовет `repo-context` при нехватке контекста) | **Tier M** | Автоматически поднимает `repo-context bootstrap`/`change` + `CTX-016` + кросс-таб `egm`; перед Wave 1 пишется интерактивный `render.py`; `init-worktree` ставит `PreToolUse`-хуки и песочницу; финальный `fold` держит `context/` свежим. |
| Новый проект с нуля или многодневный рефакторинг (`7+` юнитов / `> 2 ч`) | **`repo-context init`** (`roadmap.md`) → Slice-by-Slice **`herdr-orchestrate`** + **`herdr-hud watch`** | **Tier L (Marathon)** | Переживает ночные `429`/квоты, зависания воркеров, Compaction Cliff Лида (через `handoff.md`) и держит `main` зелёным 100% времени. |
| Поделиться архитектурой готовой системы с командой / для онбординга | **`interactive-architecture-guide`** | `single-file` (или `multi-file`) | Живая SVG-диаграмма с анимацией пакетов и реальными путями к файлам, открывается двойным кликом. |

> **Скоуп автозапуска `rules/AGENTS.md`:** внутри Herdr (`HERDR_ENV=1`) правило автоматически включает `herdr-orchestrate` только для **мутирующих** фич, многофайловых багфиксов, рефакторингов, миграций и многошаговых поставок. Чисто read-only исследования/аудиты, Q&A, тривиальные однофайловые правки и самостоятельные `/egm:*` ревью **явно исключены** (если пользователь сам не попросил параллельные вкладки).

---

## 2. Первичная настройка за 2 минуты (One-Time Setup)

### 2.1. Автоматическая установка (`macOS`, `WSL`, `Linux`)

Из корня склонированного репозитория `herdr-sdd`:

```bash
git clone https://github.com/igenexxx/herdr-sdd.git
cd herdr-sdd && ./install.sh

# Или одной командой (склонирует в ~/.local/share/herdr-sdd):
# curl -fsSL https://raw.githubusercontent.com/igenexxx/herdr-sdd/main/install.sh | bash

# Проверить все 24 харнеса, песочницу, интеграции и статус плагина:
herdr-sdd-doctor
```

Скрипт `install.sh` сам определит платформу (`macos` / `wsl` / `linux`), проверит нативные `python3 >= 3.10` и `node >= 20` (на **WSL** отфильтрует Windows `/mnt/c/.../*.exe` и предупредит, если установлен только Windows `herdr.exe`), пробросит `herdr-hud`, `herdr-sdd-doctor` и `herdr-sdd-mcp` в `~/.local/bin`, разложит симлинки 4 скиллов в `~/.agents/skills` и во все найденные харнесы из `$HOME`-относительной таблицы 9 харнесов (`~/.claude`, `~/.gemini/config`, `~/.codex`, `~/.copilot`, `~/.cursor`, `~/.config/opencode`, `~/.hermes`, `~/.kiro`, `~/.pi/agent`), добавит `~/.local/bin` в `~/.zshrc` / `~/.bashrc`, настроит сайдбар Herdr (`setup-sidebar`), обновит устаревшие интеграции через `plugin/doctor.py --fix-integrations` и (при запущенном сервере Herdr) идемпотентно прилинкует нативный плагин (`herdr plugin link`).

Поддерживаются флаги: `--dry-run`, `--no-modify-path`, `--no-sidebar`, `--no-plugin` (полностью независим от `--no-sidebar`), `--repo-dir <dir>`, `--uninstall` (удаляет только симлинки и вызывает `herdr plugin unlink herdr-sdd`, не трогая реальные файлы и директории), `--help`.

> **Для WSL:** запускай установщик, `herdr-sdd-doctor` и сам `herdr` внутри Linux-дистрибутива WSL (не в PowerShell/Git Bash), храни репозитории в `~/...` (ext4, не `/mnt/c/...`) и ставь нативный Linux `herdr` командой `curl -fsSL https://herdr.dev/install.sh | sh`. `.gitattributes` фиксирует `LF` для скриптов, `*.toml`, `herdr-hud`, `herdr-sdd-doctor` и `herdr-sdd-mcp`, чтобы `core.autocrlf=true` не ломал shebang'и.

**Альтернатива — установка как нативного плагина (Herdr + кросс-харнес манифесты и `rules/AGENTS.md`):**

```bash
# Нативный плагин Herdr 0.9.5+
herdr plugin link /path/to/herdr-sdd

# Плагины харнесов
claude plugin marketplace add igenexxx/herdr-sdd && claude plugin install herdr-sdd@herdr-sdd
agy plugin install https://github.com/igenexxx/herdr-sdd
# codex plugin marketplace add igenexxx/herdr-sdd && codex plugin add herdr-sdd@herdr-sdd
```

**Обязательный плагин `egm` (`google/elephant-goldfish-model`) для ревью спек и планов (`Tier M/L`):**

```bash
claude plugin marketplace add google/elephant-goldfish-model && claude plugin install egm@egm
agy plugin install https://github.com/google/elephant-goldfish-model
# codex plugin marketplace add google/elephant-goldfish-model && codex plugin add egm@egm
```

### 2.2. Нативный плагин `herdr-plugin.toml` и диагностика `herdr-sdd-doctor`

Манифест `herdr-plugin.toml` (`id = "herdr-sdd"`, `min_herdr_version = "0.9.5"`) намеренно не регистрирует глобальные `[[events]]`/`[[startup]]` хуки, чтобы не плодить фоновые процессы на посторонних воркспейсах (0 предупреждений в `herdr plugin list`):

- **5 действий в палитре Herdr:** `sdd:dashboard` (popup-дашборд), `sdd:verify-branch` (детерминированная проверка ветки), `sdd:jump-blocked` (переход к первой заблокированной/упавшей панели воркера), `sdd:doctor` (отчёт диагностики), `sdd:open-artifact` (безопасный read-only просмотр файла воркспейса до 400 строк с блокировкой секретов и symlink-побегов).
- **2 панели:** `sdd-dashboard` (`popup`, `88% × 78%`) и `sdd-doctor` (`split`).
- **2 кликабельных link-хендлера в терминале:** `.orchestrator/report-*.md` и `context/changes/...`.
- **`herdr-sdd-doctor`:** проверяет версии `python3 >= 3.10`, `node >= 20`, `git`, `herdr >= 0.9.5` (Protocol 22), `herdr-hud`, `egm`, опциональную готовность **Jujutsu (`jj`)** (бинарник, версия и признак colocated `.jj/`+`.git`), пробу локального loopback-бинда **OTLP (`127.0.0.1:0`)**, готовность локального MCP-сервера (`prereqs.mcp`) и список сохранённых/доступных SSH-машин Herdr (`machines`), статус плагина `herdr-sdd` (`v2.0.0`), живую пробу OS-песочницы (`bwrap` на Linux/WSL, `/usr/bin/sandbox-exec` на macOS), все **24 харнеса Herdr** (`pi..muse`, отсеивая WSL `/mnt/*` и IDE-бинарник `cursor --merge`), **9 skill-корней** и **18 интеграций** (`herdr integration status`). Флаг `--fix-integrations` обновляет устаревшие интеграции только для реально установленных нативных харнесов (`--install-missing` дополнительно ставит отсутствующие; `--json` отдаёт структурированный отчёт).

### 2.3. Нативный сайдбар Herdr (`$goal`, `$progress`, `$task`)

```bash
# Один раз добавляет токены в ~/.config/herdr/config.toml (с авто-бэкапом и herdr config check)
herdr-hud setup-sidebar
herdr server reload-config
```

> Когда активной сессии `herdr-hud` нет, пустые токены `$goal`, `$progress`, `$task` автоматически скрываются и не занимают места в сайдбаре.

---

## 3. Четыре рабочих сценария с готовыми промптами

Запускай агента (`claude`, `agy`, `codex`) **внутри панели Herdr** (`HERDR_ENV=1`).

### Сценарий А: Быстрая ежедневная задача с живым HUD (`herdr-hud` solo)
Подходит для миграций, массовых правок, отладки флапающих тестов или бенчмарков, где не нужен полноценный SDLC-оркестратор.

**Промпт:**
> Включи `herdr-hud`, сделай в верхней панели живой кастомный `render.py`, который каждую секунду считает оставшиеся вхождения `: any` в `src/` и показывает прогресс-бар по файлам, и аккуратно замени все `any` на type predicates с прогоном тестов.

**Что произойдёт:** агент вызовет `herdr-hud start` (автоматически подключаясь по прямому Protocol 22 Unix-сокету `herdr.sock`), положит быстрый скрипт в `$TMPDIR/herdr-hud/.../render.py` (репозиторий останется идеально чистым), а сверху над чатом в реальном времени будет двигаться burn-down шкала.

---

### Сценарий Б: Фича в существующем проекте (`repo-context` → `herdr-orchestrate`)

**Вариант 1 — Двухшаговый (рекомендуется для важных фич, чтобы утвердить спеку до кода):**
1. *Шаг 1 (проектирование):*
   > Через `repo-context` сделай change-пак с `plan.json` для добавления OAuth PKCE авторизации. Прогони `validate-context.mjs` (включая `CTX-016`) и ревью спеки через `egm-implementation-readiness`.
2. *Шаг 2 (исполнение после твоего «ОК»):*
   > Запусти `herdr-orchestrate` по активному change-паку.

**Вариант 2 — В один промпт:**
> Через `repo-context` подготовь change-пак с `plan.json` для <задачи>, проверь `CTX-016` и сразу выполни его через `herdr-orchestrate` до финального `fold`.

**Что произойдёт автоматически:**
1. Оркестратор проверит `plan.json` валидатором `CTX-016` и скомпилирует его в `.orchestrator/state.json` + `events.jsonl` через `orch-guard.py hydrate`.
2. Сам откроет верхний `herdr-hud` (`--sdd`) и **до запуска воркеров** напишет кастомный `<session_dir>/render.py` (или полнопанельный `full_render.py`) с колонками, прогресс-барами, спарклайнами и интерактивными вкладками `data["ui"]` (`1-4`/`Tab`/`h`/`j`/`k`). Встроенный канвас по умолчанию остаётся только для тривиальных задач.
3. Поднимет **реальные фоновые табы Herdr** и изолированные worktree через `orch-guard.py init-worktree` (нативный `herdr worktree create --no-focus --trust-repository` с фолбэком на `git worktree add`, установка `PreToolUse`-хуков и OS-песочницы до старта агента). При ревью спеки через `egm` (`/egm:egm-review` в вкладке `spec:egm`) Лид сам отвечает на интерактивные TUI/чат-гейты `egm` через `herdr agent send-keys` и `herdr agent prompt`, опираясь на `context/` и код.
4. Прогонит QA (включая живой браузер, если затронут UI), Security и Code Review; перед каждым squash-merge пропустит ветку через Refinery (`git rebase` + чистые тесты + `orch-guard.py verify-branch`).
5. В финале запустит юнит `docs:fold`, который вольёт дельты спеки в канонический `context/`, перенесёт change-пак в `context/changes/archive/` и пройдёт `validate-context.mjs --strict`. **Ничего не пушится на remote без твоей явной команды.**

---

### Сценарий В: Новый проект с нуля или многочасовой марафон (`Tier L`)

1. **Инициализация проекта:**
   > Через `repo-context init` спроектируй архитектуру, `guardrails-and-nfr.md`, `open-questions.md` (с явными `Default`) и по-слайсовый `plan/roadmap.md` для <идеи продукта>. Прогони `egm-design` и `egm-zoom-out`.
2. **Запуск марафона:**
   > Запусти `herdr-orchestrate` в марафон-режиме (Tier L) по `context/plan/roadmap.md` слайс за слайсом, с включённым `herdr-hud watch` и `caffeinate`.

**Как конвейер переживает 8–24+ часов:**
- Лид идёт циклом по слайсам: `change (Slice K + plan.json)` → волны воркеров → `Refinery` → `verify & fold` → генерация `.orchestrator/handoff.md` (`orch-guard.py handoff`) и сброс/компактизация собственного контекста Лида → `Slice K+1`.
- Все изменения состояния пишутся под `fcntl.flock` в `events.jsonl` (`orch-guard.py record-event`) и при любом сбое восстанавливаются командой `orch-guard.py rebuild-state` без потери runtime-полей Лида (`hud`, `watchdogPaneId`, `sleepGuard`, `ownedTabs`).
- В отдельной панели `cmd:watchdog` работает `herdr-hud watch` (0 LLM-токенов, пробуждение по событиям `HerdrEventStream`): при `429` / исчерпании окна квоты показывает таймер обратного отсчёта в HUD и будит Лида после открытия окна.
- **Автономный вызов `repo-context` на старте и по ходу работы:** если в проекте ещё нет `context/` (`init` / `bootstrap`) или нет активного `plan.json` (`change`), `herdr-orchestrate` сам запускает `repo-context` в отдельной вкладке `docs:context`.
- На macOS держится таймированный `caffeinate -dims -t ...` с авто-продлением (строго по одному owned PID, без `killall`).

---

### Сценарий Г: Живой архитектурный гайд по готовому коду (Visual 2.0)

> Через `interactive-architecture-guide` построй интерактивный архитектурный гайд (на русском) по текущему репозиторию и проверь его через `validate-guide.mjs --repo .`.

*(По умолчанию гайд генерируется на техническом английском `lang="en"`. Также можно скомпилировать модель D2 `.d2`, LikeC4 `.c4`/`.likec4` или JSON `.json` напрямую в оффлайн `single-file` HTML через `layout-guide.mjs` с встроенным беззависимостным ортогональным движком `--engine builtin` или опциональным внешним `ELK.js` `--engine elk --elk-module ...`, с LCA-трансляцией рёбер вложенных контейнеров; результат проходит `validate-guide.mjs --strict` и открывается в чате через MCP App `ui://herdr-sdd/architecture-guide`.)*

---

## 4. Как устроена защита под капотом (Safety 2.0 & Protocol 22)

### 4.1. Превентивная защита Safety 2.0 (`init-worktree`, `PreToolUse`-хуки и OS-песочница)

Команда `orch-guard.py init-worktree` настраивает защиту **до запуска агента**, не давая воркеру изменить чужие файлы или прочитать секреты даже с флагами авто-подтверждения:

- **Политики вне worktree (`0o700`/`0o600`):** файл `unit-policy-<unitId>.json` сохраняется в `<primary-repo>/.orchestrator/policies/` (для связанных git worktree и вторичных `jj`-воркспейсов указатели `.git` / `.jj/repo` разрешаются в корневой репозиторий, за пределы `worktreeRoot`), поэтому воркер не может подменить собственную политику.
- **Диалектные fail-closed `PreToolUse`-хуки (`pre_tool_guard.py --dialect {agy,claude,copilot}`):**
  - `agy` → `.agents/hooks.json` (блокировка через exit `0` + `{"decision":"deny","reason":"..."}`, так как `agy` fail-open на ненулевом коде возврата);
  - `claude` → `.claude/settings.local.json` (блокировка через stderr + exit `2`, плюс `"sandbox": {"enabled": true}` при активной песочнице);
  - `copilot` → `.github/hooks/herdr-sdd-guard.json` (блокировка через stderr + exit `2`);
  - Если целевой файл уже отслеживается (`git ls-files --error-unmatch` или `jj file list`), установка безопасно пропускается со статусом `conflict-tracked-hook`; неотслеживаемые хуки и `.orchestrator/`/`.evidence/` атомарно добавляются под `fcntl.flock` в `<git-common-dir>/info/exclude` и (для `jj`) в секцию `[snapshot] auto-track` файла `<primary>/.jj/repo/config.toml`, чтобы `jj` не включал локальные хуки в автоснапшот.
- **Что жёстко блокируется `pre_tool_guard.py` и `shell_guard.py`:** выход за пределы `worktreeRoot` (включая симлинки через `os.path.realpath`), запись в control-plane (`.git/**`, `.jj/**`, `.agents/**`, `.claude/**`, `.github/hooks/**`, `.mcp.json`, `.orchestrator/**` кроме отчётов `.orchestrator/report-*.md`, `.orchestrator/screenshots/**`, `.evidence/**`), чтение/запись секретов (`.ssh`, `.aws`, `.gnupg`, `.kube`, `.config/gh`, `.config/gcloud`, `.docker/config.json`, `.netrc`, `.npmrc`, `.pypirc`, `.env`/`.env.*` кроме `.env.example`/`.env.sample`, `*.pem`/`*.key`/`*.p12`/`*.pfx`, `id_rsa`/`id_ed25519`, `credentials.json`), выход за `ownedPaths`/`immutablePaths`, запись в `readonly`-режиме, а также шелл-команды `git push`, `git reset --hard`, `jj git push`, `jj op|operation restore|undo|abandon`, `jj undo`, `jj abandon`, `jj restore`, `jj workspace add|forget|rename`, `gh pr create/merge`, деструктивный `rm -rf` по `/` или `~/$HOME` и `curl|wget ... | sh/python/node`.
- **OS-песочница и 4 уровня безопасности (`safetyTier`):** на Linux/WSL выполняется живая проба `bwrap --ro-bind / / --dev /dev --proc /proc /bin/true` (корректно ловит ограничения AppArmor userns в Ubuntu 24.04+), на macOS проверяется `/usr/bin/sandbox-exec`. Флаги по умолчанию: `agy` → `--sandbox`, `codex` → `--sandbox workspace-write`, `claude` → `sandbox.enabled = true`.
  - `agy`, `claude`: `hook+sandbox` (или `hook-only`, если OS-песочница недоступна);
  - `copilot`: `hook-only`;
  - `codex`: `sandbox-only` (или `post-hoc-only`);
  - Остальные 20 харнесов Herdr: `post-hoc-only` (обязательный Refinery `verify-branch`).
- **Нюанс linked git worktree / secondary `jj` workspace и `--no-sandbox`:** `.git`-файл связанного worktree указывает на `<git-common-dir>`, а `.jj/repo` вторичного `jj`-воркспейса — на `<primary>/.jj/repo` (и colocated `.git`) вне `worktreeRoot`; для операций VCS песочнице нужен доступ на запись к этим путям (возвращается в `sandbox.writableExtraPaths`). Явное отключение `--no-sandbox` фиксируется в `.orchestrator/decisions.md` и событием `sandbox.disabled` в `events.jsonl`.
- **Подключаемый `VcsAdapter` (`git` и Jujutsu `jj`) и безопасный откат `vcs-rollback`:** `vcsMode: auto|git|jj` в `plan.json` (или флаг `--vcs-mode` у `init-worktree`, `verify-branch`, `vcs-rollback`) автоматически выбирает `JjVcsAdapter` при наличии `.jj/` и `GitVcsAdapter` иначе. Команда `orch-guard.py vcs-rollback --worktree <dir> --target <ref|op_id>` по умолчанию выполняет **изолированный откат только одного воркспейса** (`git reset --hard` или `jj new` + `jj abandon` локальных потомков), не затрагивая соседние параллельные юниты; глобальный `jj op restore <op_id>` включается только явным `--global-op` и жёстко отклоняется при наличии активных соседних юнитов в `state.json`.

### 4.2. Одиннадцать проверок `orch-guard.py verify-branch` (Refinery + Anti-Reward-Hacking)

Перед каждым локальным squash-merge в базовую ветку Лид обязан прогнать `orch-guard.py verify-branch`. Код возврата `1` жёстко блокирует мерж при любом нарушении:

| Код нарушения | Что ловит |
|---|---|
| `REBASE_REQUIRED` | `HEAD` ветки не содержит последний коммит `<base-branch>`. |
| `IMMUTABLE_MODIFIED` | Отредактирован файл из `immutablePaths` (`--allow-immutable` разрешён только для `docs:context`/`docs:fold`). |
| `OUT_OF_SCOPE_EDIT` | Изменён файл вне `ownedPaths` юнита. |
| `TEST_SKIP_INJECTED` | В тестовых файлах появились новые `it.skip(`, `test.skip(`, `t.Skip(`, `@unittest.skip`, `@pytest.mark.skip`, `#[ignore]`. |
| `LINT_SUPPRESSION_INJECTED` | В нетестовых исходниках появились новые подавления линтера (`eslint-disable`, `noqa`, `nolint`, `@ts-ignore`, `@ts-nocheck`). |
| `TEST_DELETED` | Суммарное число объявлений тестов в кодовых тестовых файлах ветки уменьшилось. |
| `PLAN_NOT_FOUND` | Указанный `--plan` файл отсутствует (fail-closed, без тихого отката на дефолты). |
| `UNKNOWN_UNIT` | Указанный `--unit` не найден в `plan.units`. |
| `DIRTY_WORKTREE` | Незакоммиченные или неотслеживаемые файлы вне `.orchestrator/` и `.evidence/`. |
| `READONLY_UNIT_MODIFIED` | Юнит в режиме `readonly` сделал коммит или оставил грязный worktree. |
| `SYMLINK_ESCAPE` | Изменённый симлинк ведёт за пределы `worktreeRoot` или нарушает `ownedPaths`/`immutablePaths`. |

### 4.3. Protocol 22 `herdr.sock`, локальный OTLP FinOps-коллектор и Zero-LLM Watchdog (`herdr-hud`)

- **Прямой сокет `herdr.sock` (`--transport auto|socket|subprocess` / `HERDR_HUD_TRANSPORT`):** `SocketHerdrClient` общается с сервером Herdr напрямую по `AF_UNIX` NDJSON (с проверкой UID владельца сокета, таймаутом и лимитом фрейма 8 MiB), полностью устраняя ежесекундные `subprocess`-форки. `AdaptiveHerdrClient` автоматически переключается на `SubprocessHerdrClient` с экспоненциальным backoff (`1..30s`) при сетевых/протокольных ошибках, а `HerdrEventStream` подписывается на `events.subscribe` для мгновенного пробуждения HUD и Watchdog.
- **Локальный OTLP/HTTP JSON FinOps-коллектор (`herdr-hud otlp`):** работает на stdlib Python строго на `127.0.0.1` (`--port 0`, маршруты `/v1/metrics` и `/v1/traces`), отклоняет не-loopback `Host`/`Origin` (`403`), `Transfer-Encoding` (`400`), тела `> 2 MiB` (`413`) и `NaN`/бесконечность/глубокую вложенность (`400`). Пишет агрегат трат в выделенный single-writer `<session_dir>/finops.json` (без гонок с `state.json`, с защитой от двойного счёта metrics/traces) и PII-очищенные метаданные в `0o600` ротируемый `<session_dir>/otel-traces.jsonl` (`10 MiB`, без сохранения текстов промптов/ответов). Воркерам передаётся окружение `build_otlp_env(endpoint, unit_id)` (`OTEL_EXPORTER_OTLP_PROTOCOL=http/json`, `OTEL_RESOURCE_ATTRIBUTES=herdr.unit_id=<uid>`), а шапка HUD показывает `💰 $X.XX/$Y.YY · N% cache`, `⚠ BUDGET` и `↻ FAILOVER <from>→<to>`.
- **Бюджетный предохранитель (`budgetUsd` / `budget_override_usd`):** `herdr-hud watch` проверяет превышение root/per-unit `budgetUsd` до обработки cooldown, один раз будит простаивающего Лида и ставит запуск новых волн на паузу (`budget_exceeded`). После одобрения человеком лимит поднимается на лету без редактирования неизменяемого `plan.json`: `herdr-hud update --state-json '{"budget_override_usd": 25.0}'`.
- **Безопасное пробуждение Лида:** `herdr agent prompt` разрешён только когда Лид строго `idle`/`done`, а fail-closed проверка `pane_read_detection` подтверждает `bg_shells == 0` и `subagent_count == 0`, с интервалом `wake_cooldown_sec` (`180` с).
- **3-фазный diff-фильтр, кросс-провайдерный `quota_failover` и квоты vs биллинг:** `watchdog_filters.py` отслеживает состояния `OUTSIDE → HEADER → HUNK`, подавляя ложные срабатывания внутри git diff. Когда `429` ловит воркер (не Лид) и в `fallbackKinds[]` есть незаблокированный харнес, watchdog сохраняет `status: "quota_failover"` и повторяет пробуждение Лида на следующих тиках, если Лид был занят (`failover_await_lead`). Если `429` получил сам Лид или fallback исчерпан — включается таймер `⏸ QUOTA <mm:ss>`, а исчерпание баланса (`credit balance`, `insufficient_quota`) переводит цикл в непробуждаемый `billing_blocked`.
- **Детекция зависаний (`stall` / `thrash`):** отслеживает `(pane.revision, git_fingerprint)` и запускает Circuit Breaker (`orch-guard.py vcs-rollback` к зелёному коммиту + `negativeConstraints` + перезапуск; после 3 неудач юнит переводится в `blocked`, а независимые ветки DAG продолжаются).

### 4.4. Кросс-провайдерный `429` failover, `repo-context` интероп (`CTX-015`/`CTX-017`) и `references/`

- **Модульная документация `herdr-orchestrate` (`SKILL.md < 24 KB`):** подробные таблицы маршрутизации, Safety 2.0 (`git`/`jj`) и плейбуки вынесены в `skills/herdr-orchestrate/references/` (`model-routing-and-subagents.md`, `safety-hooks-and-worktrees.md`, `phase-playbooks.md`).
- **Динамический выбор моделей и кросс-провайдерный `429` failover (`config/model-routing.json`, `failover_router.py`):** все ID моделей, флаги запуска, `defaultFallbackKinds` и политики субагентов вынесены из кода (токены `@tier:<tier>` разрешаются динамически). Четыре тира (`fast → balanced → paired → frontier`), живой `probe-harness`, авто-эскалация при повторе (`attempts >= 1` / `--escalate`), обход квотных моделей (`--blocked-model`) и кросс-провайдерное переключение по `fallbackKinds` (`unit > plan > config`) через повторяемый `--blocked-kind <kind>`: `blockedKinds[]` накапливается в `state.json` (исключая пинг-понг), чужие `kindPinned`/`modelPinned` очищаются, выставляются `failoverFromKind`/`failoverExhausted`, а в `events.jsonl` пишется событие `unit.failover`.
- **Мультибэкенд-интероп SDD и git-дрейф в `repo-context` (`CTX-015`, `CTX-017`):** `change_backend` поддерживает `repo-context`, `openspec` (`openspec/`), `spec-kit` (`.specify/` + `.specify/specs/` или `specs/`), `kiro` (`.kiro/specs/`) и `beads` (`.beads/` + открытые задачи `.beads/issues.jsonl`), блокируя двойной учёт активных трекеров (`CTX-015`). Новое правило `CTX-017` предупреждает о значительном git-дрейфе файлов из `code_refs` с момента `verified_commit` (автоматически исключая канонические документы из `touches_canonical` активного change-пака до `fold`; отключается флагом `--no-git-drift`).
- **3 политики сессий и независимость ролей:** `REUSE_WARM` → `COMPACT_AND_REUSE` → `START_FRESH`; автор кода никогда не ревьюит сам себя; при перенацеливании worktree/workspace на новый юнит повторно вызывается `orch-guard.py init-worktree` для обновления политики и хуков.

### 4.5. Локальный MCP-сервер (`herdr-sdd-mcp`), MCP Apps, Visual 2.0 и удалённые воркеры (`herdr --machine`)

- **Тонкий локальный MCP-сервер (`mcp_server/` — `herdr-sdd-mcp`, Python 3.10+ stdlib):** поддерживает `--transport stdio` (по умолчанию) и loopback-only `--transport http --host 127.0.0.1 --port 0` (`/mcp` с проверками `Host`/`Origin` `403`, обязательным `Content-Type: application/json` `415`, запретом `Transfer-Encoding` `400`, лимитом `2 MiB` `413`, защитой от `NaN` `400`, сессиями `Mcp-Session-Id` до `64` и семафором на `16` обработчиков `503`). Регистрируется с нулём предупреждений через корневой `mcp_config.json` (Antigravity) и встроенный `mcpServers` в `.claude-plugin/plugin.json` (Claude Code).
  - **7 тулов без дублирования логики:** `sdd_validate_context`, `sdd_validate_guide`, `sdd_doctor`, `sdd_verify_branch` (проверяет соседние linked worktree через `git rev-parse --git-common-dir`), `sdd_hud_dashboard`, `sdd_architecture_guide` и `sdd_request_approval`.
  - **Durable MCP Tasks (`io.modelcontextprotocol/tasks`) и §7 Elicitation:** асинхронные задачи (`tasks/get`, `tasks/result`, `tasks/list`, `tasks/cancel`, `tasks/update`) и неблокирующие запросы человеческих подтверждений (`git_push`, `budget_override_usd`, `global_op_rollback`, `deploy_prod`) в статусе `input_required` со строгой проверкой схемы.
  - **Оффлайн MCP Apps (`io.modelcontextprotocol/ui`):** `ui://herdr-sdd/hud-dashboard` и `ui://herdr-sdd/architecture-guide` (`text/html;profile=mcp-app`, пустой CSP `connectDomains`/`resourceDomains`, ноль внешних URL и `innerHTML`, `postMessage`-мост с проверкой `event.source === window.parent`).
- **Удалённые SSH-воркеры (`herdr --machine`, `scripts/remote_machine.py`):** в `plan.json` юнита можно указать `machine` и переносимый `remoteCwd` (проверяется `CTX-016` и гидратируется в `state.json`). Команды `orch-guard.py probe-machines --json` и `orch-guard.py remote-plan --plan ... --unit ... --dry-run --json` проверяют доступность сохранённой SSH-машины и строят dry-run argv строго по белому списку подкоманд (`workspace`, `tab`, `pane`, `agent`, `worktree`, `api`, отклоняя ведущий `-` и небезопасные пути). В `herdr-hud` удалённые юниты отображаются с очищенным бейджем `@<machine>` и не помечаются ложно как `stale` из-за отсутствия локального `paneId`.

---

## 5. Шпаргалка CLI-команд, Herdr и Troubleshooting

### Основные CLI-команды

```bash
# === Диагностика, локальный MCP и плагин ===
herdr-sdd-doctor                                     # Проверка 24 харнесов, песочницы, плагина, jj, OTLP, MCP и SSH-машин
herdr-sdd-doctor --json                              # Машиночитаемый JSON-отчёт (включая prereqs.mcp и machines)
herdr-sdd-doctor --fix-integrations                  # Обновить устаревшие интеграции для установленных харнесов
herdr-sdd-mcp --transport stdio --repo .             # Запустить локальный MCP-сервер по stdio (или --transport http --port 0)
herdr plugin action list                             # Показать 5 действий плагина herdr-sdd
herdr plugin action invoke herdr-sdd.sdd:dashboard   # Открыть popup-дашборд SDD

# === herdr-hud (с Protocol 22 сокетом и локальным OTLP FinOps) ===
herdr-hud setup-sidebar                              # Разовая настройка токенов в ~/.config/herdr/config.toml
herdr-hud --transport auto start --goal "OAuth PKCE" --sdd
herdr-hud otlp --port 0 --session-dir "$SESSION_DIR" --plan context/changes/<slug>/plan.json
herdr-hud update --phase "Wave 2" --progress "3/6" --worker "w1:p3=dev-back:u03" --track-tab "w1:t2"
herdr-hud update --state-json '{"budget_override_usd": 25.0}'   # Поднять лимит после ⚠ BUDGET без правки plan.json
herdr-hud status                                     # JSON-статус HUD и всех агентов воркспейса + worktree
herdr-hud watch --session-dir "$SESSION_DIR"         # Запустить Zero-LLM Marathon Watchdog (или --once)
herdr-hud stop                                       # Закрыть HUD-панель и очистить сайдбар (--close-workers закроет табы)

# === orch-guard.py ===
python3 ~/.agents/skills/herdr-orchestrate/scripts/orch-guard.py probe-harness \
  --all-installed --cache .orchestrator/harness-capabilities.json --refresh
python3 ~/.agents/skills/herdr-orchestrate/scripts/orch-guard.py hydrate \
  --plan context/changes/<slug>/plan.json --state .orchestrator/state.json [--kind agy|claude|opencode] [--blocked-kind <kind>]
python3 ~/.agents/skills/herdr-orchestrate/scripts/orch-guard.py init-worktree \
  --plan context/changes/<slug>/plan.json --unit u01 --worktree ../repo-wt/u01 \
  --branch slice/u01 [--vcs-mode auto|git|jj] [--use-herdr-worktree] [--no-sandbox]
python3 ~/.agents/skills/herdr-orchestrate/scripts/orch-guard.py record-event \
  --state .orchestrator/state.json --type unit.status --actor lead --unit u01 \
  --unit-patch '{"status":"running","paneId":"w1:p3"}'
python3 ~/.agents/skills/herdr-orchestrate/scripts/orch-guard.py rebuild-state \
  --state .orchestrator/state.json
python3 ~/.agents/skills/herdr-orchestrate/scripts/orch-guard.py resolve-models \
  --state .orchestrator/state.json --unit u01 [--escalate] [--blocked-model "<model-id>"] [--blocked-kind "<kind>"] [--refresh-harnesses]
python3 ~/.agents/skills/herdr-orchestrate/scripts/orch-guard.py verify-branch \
  --base main --worktree ../repo-wt/u01 --plan context/changes/<slug>/plan.json --unit u01 [--vcs-mode auto|git|jj]
python3 ~/.agents/skills/herdr-orchestrate/scripts/orch-guard.py vcs-rollback \
  --worktree ../repo-wt/u01 --target "<commit-ref-or-op-id>" [--vcs-mode auto|git|jj] [--global-op] [--state .orchestrator/state.json]
python3 ~/.agents/skills/herdr-orchestrate/scripts/orch-guard.py probe-machines --json
python3 ~/.agents/skills/herdr-orchestrate/scripts/orch-guard.py remote-plan \
  --plan context/changes/<slug>/plan.json --unit u01 [--machine build-linux-1] --dry-run --json
python3 ~/.agents/skills/herdr-orchestrate/scripts/orch-guard.py handoff \
  --state .orchestrator/state.json --out .orchestrator/handoff.md --note "Slice 4 merged"

# === Валидаторы и Visual 2.0 компилятор ===
node ~/.agents/skills/repo-context/scripts/validate-context.mjs --repo . --mode active --strict [--no-git-drift]
node ~/.agents/skills/interactive-architecture-guide/scripts/layout-guide.mjs --input model.d2 --engine auto --out guide/index.html
node ~/.agents/skills/interactive-architecture-guide/scripts/validate-guide.mjs --entry guide/index.html --repo .
```

### Полезные приёмы управления в Herdr
- **Мышкой потянуть горизонтальную границу HUD:** высота верхней панели сразу пересчитается на следующем `1 Hz` тике.
- **Интерактивные клавиши в верхней панели HUD:** `1`–`4` / `Tab` / `←` `→` (вкладки вида), `h` (скрыть/показать завершённые `✓`), `j`/`k` или `↑`/`↓` (прокрутка), `r` (обновить), `q` (закрыть HUD).
- **Зум чата на 100% высоты:** `Ctrl+B z` временно разворачивает активную панель Лида поверх HUD.
- **Быстрый прыжок к заблокированному воркеру:** действие плагина `sdd:jump-blocked` или клик по красному статусу `blocked` в левом сайдбаре Herdr.
- **Удалённый мониторинг (SSH / телефон):** `herdr --remote <host>` сразу показывает токены `$goal`, `$progress`, `$task` из сайдбара.

### Частые проблемы и решения

| Симптом | Причина | Что делать |
|---|---|---|
| Вместо верхней полосы обновился только левый сайдбар | Высота панели `< 28` строк (`min_split_rows` в `config/defaults.json`) | Сделай окно выше или передай `--min-rows 22` в `herdr-hud start`. |
| `bwrap` установлен, но `herdr-sdd-doctor` / `init-worktree` пишет о деградации песочницы | В Ubuntu 24.04+ / WSL AppArmor ограничивает unprivileged userns | Безопасная деградация на `hook-only` уже сработала; для полной песочницы разреши AppArmor-профиль `bwrap` или используй `--no-sandbox` (логируется в `decisions.md`). |
| `PreToolUse` хук не установлен (`conflict-tracked-hook`) | Файл `.agents/hooks.json` или `.claude/settings.local.json` уже отслеживается git | Не перезаписывается намеренно; объедини хук вручную или полагайся на OS-песочницу + Refinery `verify-branch`. |
| `agy` воркер завис при старте с `agent_not_ready` | Диалог доверия новой папке worktree | Передавай канонический `pwd -P` в `--settings '{"trustedWorkspaces":["<pwd -P>"]}'` (см. `references/model-routing-and-subagents.md`). |
| `orch-guard.py verify-branch` выдал `REBASE_REQUIRED` или `DIRTY_WORKTREE` | В `main` вмержился соседний юнит или остались незакоммиченные файлы | В worktree сделай `git status` + `git rebase main`, перезапусти `verifyCmds`, затем повтори `verify-branch`. |
| Нужна диагностика сокета `herdr.sock` | Несовпадение протокола или нестандартный путь сокета | Проверь `herdr status server` (`private_protocol: 22`) или временно переключись через `herdr-hud --transport subprocess ...`. |

---

## Связанные документы в репозитории

- [Корневой README](../README.md) · [`herdr-plugin.toml`](../herdr-plugin.toml)
- [skills/repo-context/README.md](../skills/repo-context/README.md) и [SKILL.md](../skills/repo-context/SKILL.md)
- [skills/herdr-orchestrate/README.md](../skills/herdr-orchestrate/README.md), [SKILL.md](../skills/herdr-orchestrate/SKILL.md) и [`references/`](../skills/herdr-orchestrate/references/safety-hooks-and-worktrees.md)
- [skills/herdr-hud/README.md](../skills/herdr-hud/README.md) и [SKILL.md](../skills/herdr-hud/SKILL.md)
- [skills/interactive-architecture-guide/README.md](../skills/interactive-architecture-guide/README.md) и [SKILL.md](../skills/interactive-architecture-guide/SKILL.md)

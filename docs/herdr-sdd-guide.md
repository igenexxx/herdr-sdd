# Практическое руководство: связка `repo-context` + `herdr-orchestrate` + `herdr-hud`

> Полное руководство по эксплуатации автономного Spec-Driven SDLC-конвейера поверх [Herdr `0.9.5+`](https://herdr.dev) — от 10-минутных задач с живым верхним HUD на Protocol 22 сокете до многодневных марафонов с Safety 2.0 `PreToolUse`-хуками, OS-песочницей, нативным плагином Herdr и 24-харнес диагностикой `herdr-sdd-doctor`.

---

## 1. Философия и архитектура связки

Вся система разделена на **пять чётких слоёв ответственности**, чтобы ни один инструмент не превращался в монолит, а длинные прогоны (4–48 часов) не деградировали от переполнения контекста, квот, небезопасных команд и merge-конфликтов:

```text
┌─────────────────────────────────────────────────────────────────────────────┐
│ 1. НАМЕРЕНИЕ И СПЕКА — repo-context                                         │
│    • AGENTS.md + канонический context/ (архитектура, контракты, guardrails) │
│    • Change-пак: context/changes/<YYYY-MM-DD>-<slug>/{README,spec,gates}.md │
│    • Машиночитаемый DAG: plan.json (dependsOn, disjoint ownedPaths,         │
│      узкий readRoute, immutablePaths, verifyCmds)                           │
│    • Детерминированный валидатор validate-context.mjs (CTX-001..CTX-016)    │
└────────────────────────────────────┬────────────────────────────────────────┘
                                     ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│ 2. АВТОНОМНОЕ ИСПОЛНЕНИЕ И SAFETY 2.0 — herdr-orchestrate + orch-guard.py   │
│    • Лид в главной вкладке ($HERDR_PANE_ID, 80% снизу, 100% ширины)         │
│    • orch-guard.py init-worktree: нативный herdr worktree / git worktree,   │
│      диалектные PreToolUse-хуки (agy/claude/copilot) + OS-песочница         │
│    • Конкурентная запись через fcntl.flock: events.jsonl -> state.json      │
│      (record-event / rebuild-state), политики вне worktree (0o700)          │
│    • Refinery перед каждым squash-merge: rebase + чистые тесты +            │
│      усиленный orch-guard.py verify-branch (11 кодов нарушений)             │
│    • Ротация смен Лида (handoff.md) + финальный юнит repo-context fold      │
└────────────────────────────────────┬────────────────────────────────────────┘
                                     ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│ 3. НАБЛЮДЕНИЕ И ВЫЖИВАНИЕ (0 LLM-токенов) — herdr-hud + herdr-hud watch     │
│    • Прямой Protocol 22 AF_UNIX сокет herdr.sock (--transport auto|socket|  │
│      subprocess) + HerdrEventStream (0 лишних форков на тиках @ 1 Hz)       │
│    • Верхняя 20%-я полоса (Row 1 Pulse Bar + кастомный render.py) + сайдбар │
│    • herdr-hud watch: 3-фазный diff-фильтр, авто-подъём после 429, stall    │
└────────────────────────────────────┬────────────────────────────────────────┘
                                     ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│ 4. НАТИВНЫЙ ПЛАГИН HERDR И ДИАГНОСТИКА — herdr-plugin.toml + doctor         │
│    • 5 действий (sdd:dashboard, sdd:verify-branch, sdd:jump-blocked,        │
│      sdd:doctor, sdd:open-artifact), 2 панели (popup/split), 2 link-хендлера│
│    • herdr-sdd-doctor: аудит 24 харнесов, 9 skill-корней, 18 интеграций,    │
│      живой пробы bwrap/sandbox-exec и 4-уровневой классификации безопасности│
└────────────────────────────────────┬────────────────────────────────────────┘
                                     ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│ 5. ВИЗУАЛЬНАЯ ДОКУМЕНТАЦИЯ ПОСЛЕ СБОРКИ — interactive-architecture-guide    │
│    • Zero-server анимированный SVG-гайд guide/index.html (<script id=       │
│      "guide-data"> без node:vm), ReDoS-защита парсера и проверка путей      │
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

Скрипт `install.sh` сам определит платформу (`macos` / `wsl` / `linux`), проверит нативные `python3 >= 3.10` и `node >= 20` (на **WSL** отфильтрует Windows `/mnt/c/.../*.exe` и предупредит, если установлен только Windows `herdr.exe`), пробросит `herdr-hud` и `herdr-sdd-doctor` в `~/.local/bin`, разложит симлинки 4 скиллов в `~/.agents/skills` и во все найденные харнесы из `$HOME`-относительной таблицы 9 харнесов (`~/.claude`, `~/.gemini/config`, `~/.codex`, `~/.copilot`, `~/.cursor`, `~/.config/opencode`, `~/.hermes`, `~/.kiro`, `~/.pi/agent`), добавит `~/.local/bin` в `~/.zshrc` / `~/.bashrc`, настроит сайдбар Herdr (`setup-sidebar`), обновит устаревшие интеграции через `plugin/doctor.py --fix-integrations` и (при запущенном сервере Herdr) идемпотентно прилинкует нативный плагин (`herdr plugin link`).

Поддерживаются флаги: `--dry-run`, `--no-modify-path`, `--no-sidebar`, `--no-plugin` (полностью независим от `--no-sidebar`), `--repo-dir <dir>`, `--uninstall` (удаляет только симлинки и вызывает `herdr plugin unlink herdr-sdd`, не трогая реальные файлы и директории), `--help`.

> **Для WSL:** запускай установщик, `herdr-sdd-doctor` и сам `herdr` внутри Linux-дистрибутива WSL (не в PowerShell/Git Bash), храни репозитории в `~/...` (ext4, не `/mnt/c/...`) и ставь нативный Linux `herdr` командой `curl -fsSL https://herdr.dev/install.sh | sh`. `.gitattributes` фиксирует `LF` для скриптов, `*.toml`, `herdr-hud` и `herdr-sdd-doctor`, чтобы `core.autocrlf=true` не ломал shebang'и.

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
- **`herdr-sdd-doctor`:** проверяет версии `python3 >= 3.10`, `node >= 20`, `git`, `herdr >= 0.9.5` (Protocol 22), `herdr-hud`, `egm`, статус плагина `herdr-sdd`, живую пробу OS-песочницы (`bwrap` на Linux/WSL, `/usr/bin/sandbox-exec` на macOS), все **24 харнеса Herdr** (`pi..muse`, отсеивая WSL `/mnt/*` и IDE-бинарник `cursor --merge`), **9 skill-корней** и **18 интеграций** (`herdr integration status`). Флаг `--fix-integrations` обновляет устаревшие интеграции только для реально установленных нативных харнесов (`--install-missing` дополнительно ставит отсутствующие; `--json` отдаёт структурированный отчёт).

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

### Сценарий Г: Живой архитектурный гайд по готовому коду

> Через `interactive-architecture-guide` построй интерактивный архитектурный гайд (на русском) по текущему репозиторию и проверь его через `validate-guide.mjs --repo .`.

*(По умолчанию гайд генерируется на техническом английском `lang="en"`. В `single-file` данные графа хранятся в `<script type="application/json" id="guide-data">` без `node:vm`, парсер гарантирует линейное время `O(N)` без ReDoS, отклоняет `<!--` и побеги симлинков `isInsideDir`, а SVG-шаблон защищён от NaN/XSS.)*

---

## 4. Как устроена защита под капотом (Safety 2.0 & Protocol 22)

### 4.1. Превентивная защита Safety 2.0 (`init-worktree`, `PreToolUse`-хуки и OS-песочница)

Команда `orch-guard.py init-worktree` настраивает защиту **до запуска агента**, не давая воркеру изменить чужие файлы или прочитать секреты даже с флагами авто-подтверждения:

- **Политики вне worktree (`0o700`/`0o600`):** файл `unit-policy-<unitId>.json` сохраняется в `<git-common-dir-parent>/.orchestrator/policies/` (за пределами `worktreeRoot`), поэтому воркер не может подменить собственную политику.
- **Диалектные fail-closed `PreToolUse`-хуки (`pre_tool_guard.py --dialect {agy,claude,copilot}`):**
  - `agy` → `.agents/hooks.json` (блокировка через exit `0` + `{"decision":"deny","reason":"..."}`, так как `agy` fail-open на ненулевом коде возврата);
  - `claude` → `.claude/settings.local.json` (блокировка через stderr + exit `2`, плюс `"sandbox": {"enabled": true}` при активной песочнице);
  - `copilot` → `.github/hooks/herdr-sdd-guard.json` (блокировка через stderr + exit `2`);
  - Если целевой файл уже отслеживается git (`git ls-files --error-unmatch`), установка безопасно пропускается со статусом `conflict-tracked-hook`; неотслеживаемые хуки и `.orchestrator/`/`.evidence/` атомарно добавляются в `<git-common-dir>/info/exclude` под `fcntl.flock`.
- **Что жёстко блокируется `pre_tool_guard.py`:** выход за пределы `worktreeRoot` (включая симлинки через `os.path.realpath`), запись в control-plane (`.git/**`, `.agents/**`, `.claude/**`, `.github/hooks/**`, `.mcp.json`, `.orchestrator/**` кроме отчётов `.orchestrator/report-*.md`, `.orchestrator/screenshots/**`, `.evidence/**`), чтение/запись секретов (`.ssh`, `.aws`, `.gnupg`, `.kube`, `.config/gh`, `.config/gcloud`, `.docker/config.json`, `.netrc`, `.npmrc`, `.pypirc`, `.env`/`.env.*` кроме `.env.example`/`.env.sample`, `*.pem`/`*.key`/`*.p12`/`*.pfx`, `id_rsa`/`id_ed25519`, `credentials.json`), выход за `ownedPaths`/`immutablePaths`, запись в `readonly`-режиме, а также шелл-команды `git push`, `gh pr create/merge`, `git reset --hard`, деструктивный `rm -rf` по `/` или `~/$HOME` и `curl|wget ... | sh/python/node`.
- **OS-песочница и 4 уровня безопасности (`safetyTier`):** на Linux/WSL выполняется живая проба `bwrap --ro-bind / / --dev /dev --proc /proc /bin/true` (корректно ловит ограничения AppArmor userns в Ubuntu 24.04+), на macOS проверяется `/usr/bin/sandbox-exec`. Флаги по умолчанию: `agy` → `--sandbox`, `codex` → `--sandbox workspace-write`, `claude` → `sandbox.enabled = true`.
  - `agy`, `claude`: `hook+sandbox` (или `hook-only`, если OS-песочница недоступна);
  - `copilot`: `hook-only`;
  - `codex`: `sandbox-only` (или `post-hoc-only`);
  - Остальные 20 харнесов Herdr: `post-hoc-only` (обязательный Refinery `verify-branch`).
- **Нюанс linked git worktree и `--no-sandbox`:** `.git`-файл связанного worktree указывает на `<git-common-dir>` вне `worktreeRoot`, поэтому для `git commit` песочнице нужен доступ на запись в `gitCommonDir` (возвращается в `sandbox.writableExtraPaths`). Явное отключение `--no-sandbox` фиксируется в `.orchestrator/decisions.md` и событием `sandbox.disabled` в `events.jsonl`.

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

### 4.3. Protocol 22 `herdr.sock` транспорт и Zero-LLM Watchdog (`herdr-hud watch`)

- **Прямой сокет `herdr.sock` (`--transport auto|socket|subprocess` / `HERDR_HUD_TRANSPORT`):** `SocketHerdrClient` общается с сервером Herdr напрямую по `AF_UNIX` NDJSON (с проверкой UID владельца сокета, таймаутом и лимитом фрейма 8 MiB), полностью устраняя ежесекундные `subprocess`-форки. `AdaptiveHerdrClient` автоматически переключается на `SubprocessHerdrClient` с экспоненциальным backoff (`1..30s`) при сетевых/протокольных ошибках, а `HerdrEventStream` подписывается на `events.subscribe` для мгновенного пробуждения HUD и Watchdog.
- **Безопасное пробуждение Лида:** `herdr agent prompt` разрешён только когда Лид строго `idle`/`done`, а fail-closed проверка `pane_read_detection` подтверждает `bg_shells == 0` и `subagent_count == 0`, с интервалом `wake_cooldown_sec` (`180` с).
- **3-фазный diff-фильтр и квоты vs биллинг:** `watchdog_filters.py` отслеживает состояния `OUTSIDE → HEADER → HUNK` (с подсчётом строк ханков `@@ -a,b +c,d @@`), подавляя ложные срабатывания внутри git diff, но пропуская реальные ошибки вроде `- Error: HTTP 429`. Временные лимиты (`429`, `rate limit`, `5-hour limit`) включают таймер `⏸ QUOTA <mm:ss>` с авто-пробуждением, а исчерпание баланса (`credit balance`, `insufficient_quota`) переводит цикл в непробуждаемый `billing_blocked`.
- **Детекция зависаний (`stall` / `thrash`):** отслеживает `(pane.revision, git_fingerprint)` и запускает Circuit Breaker (откат к зелёному коммиту + `negativeConstraints` + перезапуск; после 3 неудач юнит переводится в `blocked`, а независимые ветки DAG продолжаются).

### 4.4. Динамический выбор моделей, `references/` и тёплое переиспользование сессий

- **Модульная документация `herdr-orchestrate` (`SKILL.md < 24 KB`):** чтобы исключить обрезку `SKILL.md` в харнесах вроде Antigravity, подробные таблицы маршрутизации, Safety 2.0 и плейбуки вынесены в `skills/herdr-orchestrate/references/` (`model-routing-and-subagents.md`, `safety-hooks-and-worktrees.md`, `phase-playbooks.md`).
- **Динамический выбор моделей и субагентов (`config/model-routing.json`):** все ID моделей, флаги запуска и политики субагентов вынесены из кода (токены `@tier:<tier>` разрешаются динамически). Четыре тира (`fast → balanced → paired → frontier`), живой `probe-harness` с кешем `.orchestrator/harness-capabilities.json`, авто-эскалация при повторе (`attempts >= 1` / `--escalate`) и обход квотных моделей (`--blocked-model`).
- **3 политики сессий и независимость ролей:** `REUSE_WARM` → `COMPACT_AND_REUSE` → `START_FRESH`; автор кода никогда не ревьюит сам себя; при перенацеливании worktree на новый юнит (`checkout -B`) повторно вызывается `orch-guard.py init-worktree` для обновления политики и хуков.

---

## 5. Шпаргалка CLI-команд, Herdr и Troubleshooting

### Основные CLI-команды

```bash
# === Диагностика и плагин ===
herdr-sdd-doctor                                     # Проверка 24 харнесов, песочницы, плагина и интеграций
herdr-sdd-doctor --json                              # Машиночитаемый JSON-отчёт
herdr-sdd-doctor --fix-integrations                  # Обновить устаревшие интеграции для установленных харнесов
herdr plugin action list                             # Показать 5 действий плагина herdr-sdd
herdr plugin action invoke herdr-sdd.sdd:dashboard   # Открыть popup-дашборд SDD

# === herdr-hud (с Protocol 22 сокетом) ===
herdr-hud setup-sidebar                              # Разовая настройка токенов в ~/.config/herdr/config.toml
herdr-hud --transport auto start --goal "OAuth PKCE" --sdd
herdr-hud update --phase "Wave 2" --progress "3/6" --worker "w1:p3=dev-back:u03" --track-tab "w1:t2"
herdr-hud status                                     # JSON-статус HUD и всех агентов воркспейса + worktree
herdr-hud watch --session-dir "$SESSION_DIR"         # Запустить Zero-LLM Marathon Watchdog (или --once)
herdr-hud stop                                       # Закрыть HUD-панель и очистить сайдбар (--close-workers закроет табы)

# === orch-guard.py ===
python3 ~/.agents/skills/herdr-orchestrate/scripts/orch-guard.py probe-harness \
  --all-installed --cache .orchestrator/harness-capabilities.json --refresh
python3 ~/.agents/skills/herdr-orchestrate/scripts/orch-guard.py hydrate \
  --plan context/changes/<slug>/plan.json --state .orchestrator/state.json [--kind agy|claude|opencode]
python3 ~/.agents/skills/herdr-orchestrate/scripts/orch-guard.py init-worktree \
  --plan context/changes/<slug>/plan.json --unit u01 --worktree ../repo-wt/u01 \
  --branch slice/u01 [--use-herdr-worktree] [--no-sandbox]
python3 ~/.agents/skills/herdr-orchestrate/scripts/orch-guard.py record-event \
  --state .orchestrator/state.json --type unit.status --actor lead --unit u01 \
  --unit-patch '{"status":"running","paneId":"w1:p3"}'
python3 ~/.agents/skills/herdr-orchestrate/scripts/orch-guard.py rebuild-state \
  --state .orchestrator/state.json
python3 ~/.agents/skills/herdr-orchestrate/scripts/orch-guard.py resolve-models \
  --state .orchestrator/state.json --unit u01 [--escalate] [--blocked-model "<model-id>"] [--refresh-harnesses]
python3 ~/.agents/skills/herdr-orchestrate/scripts/orch-guard.py verify-branch \
  --base main --worktree ../repo-wt/u01 --plan context/changes/<slug>/plan.json --unit u01
python3 ~/.agents/skills/herdr-orchestrate/scripts/orch-guard.py handoff \
  --state .orchestrator/state.json --out .orchestrator/handoff.md --note "Slice 2 merged"

# === Валидаторы ===
node ~/.agents/skills/repo-context/scripts/validate-context.mjs --repo . --mode active --strict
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

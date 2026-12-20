# Практическое руководство: связка `repo-context` + `herdr-orchestrate` + `herdr-hud`

> Полное руководство по эксплуатации автономного Spec-Driven SDLC-конвейера поверх [Herdr `0.9.5+`](https://herdr.dev) — от 10-минутных задач с живым верхним HUD до многочасовых и многодневных марафонов.

---

## 1. Философия и архитектура связки

Вся система разделена на **четыре чётких слоя ответственности**, чтобы ни один инструмент не превращался в монолит, а длинные прогоны (4–48 часов) не деградировали от переполнения контекста, квот и merge-конфликтов:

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
│ 2. АВТОНОМНОЕ ИСПОЛНЕНИЕ — herdr-orchestrate + orch-guard.py                │
│    • Лид в главной вкладке ($HERDR_PANE_ID, 80% снизу, 100% ширины)         │
│    • Воркеры в фоновых табах Herdr и изолированных git worktree             │
│    • Адаптивный выбор тира (S / M / L) и тёплое переиспользование сессий    │
│    • Refinery перед каждым squash-merge: rebase + чистые тесты +            │
│      orch-guard.py verify-branch (защита от reward hacking и ухода из scope)│
│    • Ротация смен Лида (handoff.md) + финальный юнит repo-context fold      │
└────────────────────────────────────┬────────────────────────────────────────┘
                                     ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│ 3. НАБЛЮДЕНИЕ И ВЫЖИВАНИЕ (0 LLM-токенов) — herdr-hud + herdr-hud watch     │
│    • Верхняя 20%-я полоса над чатом (split down + swap) @ 1 Hz              │
│    • Row 1 (Pulse Bar): живые статусы всех воркеров из herdr api snapshot   │
│    • Rows 2..N (Canvas): по умолчанию агент перед стартом генерирует свой   │
│      <session_dir>/render.py под задачу; встроенный --sdd только для простых│
│    • Левый сайдбар Herdr ($goal, $progress, $task) — виден по SSH/с телефона│
│    • herdr-hud watch: пауза и авто-подъём после 429/квот, детекция stall    │
└────────────────────────────────────┬────────────────────────────────────────┘
                                     ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│ 4. ВИЗУАЛЬНАЯ ДОКУМЕНТАЦИЯ ПОСЛЕ СБОРКИ — interactive-architecture-guide    │
│    • Генерирует zero-server анимированный SVG-гайд guide/index.html         │
│      с JSON-островом <script type="application/json" id="guide-data">       │
│    • Проверяет реальные пути runtimeCode и iacOrConfigCode (alias: cdkCode) │
└─────────────────────────────────────────────────────────────────────────────┘
```

### Когда и что использовать

| Задача | Инструменты | Тир / Режим | Почему именно так |
|---|---|---|---|
| Быстрый рефакторинг, миграция 30 файлов, бенчмарк, поиск бага | Только **`herdr-hud`** | Top HUD + свой `render.py` | Ноль SDLC-церемонии, 100% ширины чата, кастомная живая метрика с диска (`rg`, `pytest`, `git diff`) за `$0` токенов. |
| Небольшая задача на `5–25 мин` (`1–2` юнита) | **`herdr-orchestrate`** (автоматически поднимет `herdr-hud`) | **Tier S (fast path)** | Без паузы на Charter, без `egm` и `plan.json` — сразу `1–2` реальных таба Herdr (`dev → qa/rev → squash-merge`). При росте скоупа до `3+` юнитов сам повышается до `Tier M`. |
| Фича/рефакторинг на `30м–2ч` (`3–6` юнитов), меняющая API/схемы | **`herdr-orchestrate`** (сам вызовет `repo-context` при нехватке контекста) | **Tier M** | Автоматически поднимает `repo-context bootstrap`/`change` + `CTX-016` + кросс-таб `egm`; перед Wave 1 пишется интерактивный `render.py`; финальный `fold` держит `context/` свежим. |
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
```

Скрипт `install.sh` сам определит платформу (`macos` / `wsl` / `linux`), проверит нативные `python3 >= 3.10` и `node >= 20` (на **WSL** отфильтрует Windows `/mnt/c/.../*.exe` и предупредит, если установлен только Windows `herdr.exe`), пробросит `herdr-hud` в `~/.local/bin`, разложит симлинки 4 скиллов в `~/.agents/skills` и во все найденные харнесы из единой таблицы 9 харнесов (`~/.claude`, `~/.gemini/config`, `~/.codex`, `~/.copilot`, `~/.cursor`, `~/.config/opencode`, `~/.hermes`, `~/.kiro`, `~/.pi/agent`), добавит `~/.local/bin` в `~/.zshrc` / `~/.bashrc` и настроит сайдбар Herdr (`setup-sidebar`). Поддерживаются флаги `--dry-run`, `--no-modify-path`, `--no-sidebar`, `--uninstall` (использует ту же таблицу и удаляет только симлинки, не трогая реальные директории).

> **Для WSL:** запускай установщик и сам `herdr` внутри Linux-дистрибутива WSL (не в PowerShell/Git Bash), храни репозитории в `~/...` (ext4, не `/mnt/c/...`) и ставь нативный Linux `herdr` командой `curl -fsSL https://herdr.dev/install.sh | sh`. `.gitattributes` фиксирует `LF`, чтобы `core.autocrlf=true` не ломал shebang'и.

**Альтернатива — установка как нативного плагина (вместе с правилом автозапуска `rules/AGENTS.md`):**

```bash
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

### 2.2. Интеграции Herdr (для авто-восстановления сессий после рестарта сервера)

```bash
herdr integration install claude
herdr integration install antigravity-cli
herdr integration install codex
herdr integration status
```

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

**Что произойдёт:** агент вызовет `herdr-hud start`, положит быстрый скрипт в `$TMPDIR/herdr-hud/.../render.py` (репозиторий останется идеально чистым), а сверху над чатом в реальном времени будет двигаться burn-down шкала.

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
1. Оркестратор проверит `plan.json` валидатором `CTX-016` и скомпилирует его в `.orchestrator/state.json` через `orch-guard.py hydrate`.
2. Сам откроет верхний `herdr-hud` (`--sdd`) и **до запуска воркеров** напишет **любой подходящий под задачу вью и раскладку** в `<session_dir>/render.py` (со строкой 1 Pulse Bar) или `<session_dir>/full_render.py` (на всю высоту верхней панели `HUD_TOTAL_ROWS × HUD_COLS`) — колонки/Bento-карточки, канбан, волновой DAG, спарклайны, прогресс-бары, живые табы, субагенты, токены, таймеры и доменные метрики с диска/git/портов (встроенные хелперы `columns`, `pad_ansi`, `sparkline`, `format_progress_bar`, `render_sdd_dashboard` доступны в `PYTHONPATH` как опциональные кирпичики, без жёсткого шаблона). Встроенный канвас по умолчанию остаётся только если задача совсем простая.
3. Поднимет **реальные фоновые табы Herdr** и отдельные `git worktree` под каждый `write`-юнит (внутренние субагенты харнеса используются только для коротких `< 60s` read-only поисков, а не вместо табов). При ревью спеки через `egm` (`/egm:egm-review` в отдельной вкладке `spec:egm`) Лид сам отвечает на интерактивные TUI/чат-гейты `egm` через `herdr agent send-keys` и `herdr agent prompt`, опираясь на `context/` и код.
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
- В отдельной панели `cmd:watchdog` работает `herdr-hud watch` (0 LLM-токенов): при `429` / исчерпании 5-часового окна квоты показывает таймер обратного отсчёта в HUD и будит Лида после открытия окна.
- **Автономный вызов `repo-context` на старте и по ходу работы:** если в проекте ещё нет `context/` (`init` / `bootstrap`) или нет активного `plan.json` (`change`), `herdr-orchestrate` сам запускает `repo-context` в отдельной вкладке `docs:context`. Если во время многодневного прогона спайк или воркер находит недокументированный модуль/контракт, Лид запускает `arch:context` (`explore`/`audit`) и `docs:context` (`write`, `ownedPaths: ["context/**", "AGENTS.md"]`), прогоняет `verify-branch --allow-immutable`, мержит в базовую ветку и перегидрирует `state.json`.
- На macOS держится таймированный `caffeinate -dims -t ...` с авто-продлением (строго по одному owned PID, без `killall`).

---

### Сценарий Г: Живой архитектурный гайд по готовому коду

> Через `interactive-architecture-guide` построй интерактивный архитектурный гайд (на русском) по текущему репозиторию и проверь его через `validate-guide.mjs --repo .`.

*(Если не написать «на русском», гайд по умолчанию сгенерируется на чистом техническом английском `lang="en"`. В режиме `single-file` данные графа хранятся в `<script type="application/json" id="guide-data">` и разбираются через `JSON.parse()` без `node:vm`, шаги используют каноническое поле `iacOrConfigCode` с обратной совместимостью по алиасу `cdkCode`, а `html-in-canvas` запрещён ради кросс-браузерной совместимости с Safari/Firefox и работы офлайн по `file://`.)*

---

## 4. Как устроена защита под капотом

### 4.1. Анатомия `context/changes/<slug>/plan.json`

`plan.json` — это контракт между планировщиком (`repo-context`), исполнителем (`herdr-orchestrate`) и визуализатором (`herdr-hud`). Правило **`CTX-016`** валидирует его **до запуска первого воркера**:

- **`dependsOn`:** проверяется отсутствие неизвестных ID и циклов в графе.
- **`ownedPaths`:** для каждой пары параллельных `write`-юнитов (не упорядоченных через `dependsOn`) математически проверяется точное пересечение глобов (`{**, **/, *, ?}`, без интерпретации `[` как класса символов) — это исключает git-конфликты ещё до создания worktree.
- **`readRoute`:** проверяется существование каждого указанного файла в репозитории; воркер читает только 3–5 нужных документов вместо всего проекта.
- **`immutablePaths`:** файлы спеки, гейтов и guardrails (`spec.md`, `gates.md`, `plan.json`, `guardrails-and-nfr.md`), которые воркерам запрещено менять во время реализации (юнит-флаг `"allowImmutableEdits": true` сохраняется при `hydrate` для `docs:fold`).
- **`verifyCmds`:** точные команды сборки/тестов, которые выполняются из чистой панели.
- **`allowTestSkips`, `allowLintSuppressions`, `allowTestDeletions` (опциональные boolean-флаги плана):** позволяют точечно ослабить соответствующую проверку `verify-branch` на уровне плана (валидируются `CTX-016` и `change-plan.schema.json`).
- **`defaultKind`, `kind`, `modelTier`, `model`, `effort`, `subagentPolicy` (опционально):** подсказки маршрутизации моделей и субагентов на уровне плана и каждого юнита (валидируются `CTX-016`).

### 4.2. Шесть проверок `orch-guard.py verify-branch` (Refinery + Anti-Reward-Hacking)

Перед каждым локальным squash-merge в базовую ветку Лид обязан прогнать `orch-guard.py verify-branch`. Код возврата `1` жёстко блокирует мерж при любом нарушении:

| Код нарушения | Что ловит | Почему критично на марафонах |
|---|---|---|
| `REBASE_REQUIRED` | `HEAD` ветки не содержит последний коммит `<base-branch>` | Исключает семантические регрессии при параллельном мерже нескольких веток. |
| `IMMUTABLE_MODIFIED` | Воркер отредактировал файл из `immutablePaths` (`spec.md`, `gates.md`, `guardrails-and-nfr.md`) | Не даёт агенту «подогнать спеку под баг» и предотвращает конфликты в `gates.md`. Для авторизованных юнитов `docs:context` / `docs:fold` (с `ownedPaths: ["context/**"]`) передаётся `--allow-immutable` (или `"allowImmutableEdits": true`). |
| `OUT_OF_SCOPE_EDIT` | Изменён файл вне `ownedPaths` юнита | Гарантирует строгую изоляцию параллельных разработчиков. |
| `TEST_SKIP_INJECTED` | В диффе кодовых тестовых файлов (`.py`, `.js`, `.mjs`, `.ts`, `.go`, `.rs` — без ложных срабатываний на `spec.md`) появились новые `it.skip(`, `test.skip(`, `t.Skip(`, `@unittest.skip`, `@pytest.mark.skip`, `#[ignore]` | Прямая защита от reward hacking на длинных автономных прогонах. |
| `LINT_SUPPRESSION_INJECTED` | В нетестовых исходниках появились новые комментированные подавления линтера (`eslint-disable`, `noqa`, `nolint`, `@ts-ignore`, `@ts-nocheck`) | Не даёт заглушать ошибки качества вместо исправления (отключается только через `"allowLintSuppressions": true` в `plan.json`). |
| `TEST_DELETED` | Суммарное число объявлений тестов (`def test_`, `func Test*`, `it(`, `test(`) в кодовых тестовых файлах ветки уменьшилось | Предотвращает «починку CI» путём удаления падающих тестов (отключается только через `"allowTestDeletions": true` в `plan.json`). |

### 4.3. Как работает `herdr-hud watch` (Zero-LLM Watchdog)

- **Безопасное пробуждение Лида с проверкой фоновой работы:** промпт через `herdr agent prompt` разрешён **только** когда статус Лида в `herdr api snapshot` строго `idle` или `done` (никогда при `working` или `blocked`), **и** дополнительная fail-closed проверка `pane_read_detection` подтверждает `bg_shells == 0` и `subagent_count == 0` (чтобы таймер простоя никогда не срабатывал, пока у Лида работают фоновые шеллы или субагенты), с минимальным интервалом `wake_cooldown_sec` (`180` с).
- **Квоты vs биллинг и динамический cooldown:** читает хвосты панелей (игнорируя строки git diff `+`/`-`), дедуплицирует уже виденные строки и разделяет временные лимиты (`429`, `rate limit`, `usage limit`, `resource_exhausted`, `5-hour limit`, `retry-after`, `hit your limit`, `status: 429`) от жёсткого исчерпания биллинга (`credit balance`, `insufficient_quota`, `billing hard limit`). Для временной квоты парсит относительное время (`retry in ...`, `retry-after: <N>`, ограничено `[30s, max_quota_cooldown_sec=21600s]`, по умолчанию `1800` с), показывает в HUD таймер `⏸ QUOTA <mm:ss>` и будит Лида после открытия окна; при биллинг-блокировке переходит в непробуждаемый статус `billing_blocked` без бесконечного цикла ретраев.
- **Детекция зависаний (`stall` / `thrash`):** отслеживает `(pane.revision, git_fingerprint)` по каждому `running`-юниту. Если нет движения `>= 25 мин` (или `>= 50 мин` нет изменений в `git status/HEAD` при вращающемся выводе), будит Лида для срабатывания **Circuit Breaker** (откат к зелёному коммиту + запись `negativeConstraints` + перезапуск в чистой сессии; после 3 неудач юнит переводится в `blocked`, а независимые ветки DAG продолжают выполняться).
- **Защита от потерянного `herdr agent wait`:** если все воркеры завершились, Лид простаивает (без активных `bg_shells`/`subagents`), а в `state.json` остались незавершённые юниты — сторож мягко будит Лида на sweep.

### 4.4. Тёплое переиспользование сессий, выбор моделей и особенности харнесов

- **Динамический выбор моделей и субагентов (`config/model-routing.json`):** все ID моделей, флаги запуска и политики субагентов вынесены из кода в конфиг (fail-closed при отсутствии/ошибке; переопределяется через `HERDR_ORCH_MODEL_CONFIG`). В `harnesses.agy.subagentPolicy` вместо захардкоженных литералов моделей используются динамические токены `@tier:<tier>` (`swarmWorker`, `swarmVerifier`), которые во время маршрутизации разрешаются в лучшую доступную (незаблокированную) модель соответствующего тира из `classifiedTiers[tier]` (с откатом на имя тира офлайн). Роли распределяются по 4 когнитивным тирам (`fast → balanced → paired → frontier`):
  - `frontier`: `arch`, `sec`, `rev`, `spike`, `sre` (глубокий анализ, безопасность, ревью);
  - `paired`: `dev-back`, `dev-front`, `dev-infra`, `dev-agent`, `perf` (реализация; для `agy` — оркестраторные пары вроде `gemini-pro-orchestrator`);
  - `balanced`: `dev`, `design`, `qa`, `docs` (базовый тир по умолчанию);
  - `fast`: `scout`, `browser` (быстрый поиск и браузерные проверки).
- **Живая интроспекция харнесов и классификация новых моделей:** при `orch-guard.py hydrate` / `resolve-models` / `probe-harness` роутер сам вызывает `<kind> --help` и (если в справке найдена именно подкоманда `models`) `<kind> models` (для `opencode` поддерживается `opencode models` + фолбэк `opencode run --help`; для `copilot` приоритет `["--allow-all", "--no-ask-user"]` выше `["--allow-all"]`; для `cursor` проверяются `cursor-agent` и `cursor`, а IDE-бинарник `cursor` с `--merge`/`--list-extensions` помечается `usable: false`, чтобы `-m --merge` не путался с флагом модели; для CLI без подкоманды `models` парсятся инлайн-алиасы и `[possible values: ...]`). Работает с **любым** `--kind` из `herdr agent start --help`, кеширует результат в `.orchestrator/harness-capabilities.json` (с TTL и `--refresh`), сам собирает `launchFlags` и `autoApproveFlags`, классифицирует даже новые модели с сортировкой по версии (`5-5` выше `4-5`), фильтрует `embedding`/`lyria`/`tts`/`whisper`, занижает `-free`/`lmstudio/`, авто-эскалирует незакреплённый юнит при повторе (`attempts >= 1` или `--escalate`) и обходит квотные модели через `--blocked-model`. В `herdr-hud` на каждой строке юнита отображается компактный бейдж `[role·model]` / `[role·tier]`.
- **Субагенты внутри панели:** в каждый бриф подрядчика (`.orchestrator/brief-<unit>-<role>.md`) автоматически подставляется `Model Policy: <subagentPolicy>` — задаёт уровни для `agy` `invoke_subagent` (`flash_lite|flash|pro`), `/swarm` (воркер vs верификатор) и `claude` `Agent` (`haiku|sonnet|opus`).
- **3 политики сессий:** `REUSE_WARM` (`< 60%` контекста, дельта-бриф с сохранением prompt cache; требуется совпадение `kind`, `modelTier`/`model` и флагов) → `COMPACT_AND_REUSE` (`/compact` с сохранением инвариантов) → `START_FRESH` (при смене стека, модели/тира, после `/swarm`/`agent-team` или дрейфе).
- **Независимость ролей:** разработчик никогда не ревьюит и не принимает сам себя — правки всегда возвращаются в его же тёплую `dev-*` сессию, а перепроверка идёт в ту же тёплую `qa`/`sec`/`rev` сессию.
- **Worktree без поломки `cwd`:** для `write`-слота после мержа ветка переключается на месте (`git -C <wt> checkout -B <next-branch> <base>`), для `readonly`-слотов используется detached worktree `slot-<role>` (`checkout --detach`).
- **Нюансы харнесов:** для `agy` автоматически передаётся канонический `realpath` worktree в `--settings '{"trustedWorkspaces":[...]}'` (чтобы не ловить блокирующий диалог доверия папки); для `claude` Agent Teams принудительно ставится `"teammateMode":"in-process"` (чтобы не плодить внешние сплиты мимо Herdr).

---

## 5. Шпаргалка CLI-команд, Herdr и Troubleshooting

### Основные CLI-команды

```bash
# === herdr-hud ===
herdr-hud setup-sidebar                              # Разовая настройка токенов в ~/.config/herdr/config.toml
herdr-hud start --goal "OAuth PKCE"                  # Запустить/переиспользовать Top HUD + Sidebar
herdr-hud update --phase "Wave 2" --progress "3/6" --worker "w1:p3=dev-back:u03" --track-tab "w1:t2"
herdr-hud status                                     # JSON-статус HUD и всех агентов воркспейса + worktree
herdr-hud watch --session-dir "$SESSION_DIR"         # Запустить Zero-LLM Marathon Watchdog (или --once)
herdr-hud stop                                       # Закрыть HUD-панель и очистить сайдбар (--close-workers закроет табы)

# === orch-guard.py ===
python3 ~/.agents/skills/herdr-orchestrate/scripts/orch-guard.py probe-harness \
  --all-installed --cache .orchestrator/harness-capabilities.json --refresh
python3 ~/.agents/skills/herdr-orchestrate/scripts/orch-guard.py hydrate \
  --plan context/changes/<slug>/plan.json --state .orchestrator/state.json [--kind agy|claude|opencode]
python3 ~/.agents/skills/herdr-orchestrate/scripts/orch-guard.py resolve-models \
  --state .orchestrator/state.json --unit u01 [--escalate] [--blocked-model "<model-id>"] [--refresh-harnesses]
python3 ~/.agents/skills/herdr-orchestrate/scripts/orch-guard.py verify-branch \
  --base main --worktree ../repo-wt/u01 --plan context/changes/<slug>/plan.json --unit u01
python3 ~/.agents/skills/herdr-orchestrate/scripts/orch-guard.py handoff \
  --state .orchestrator/state.json --out .orchestrator/handoff.md --note "Slice 1 merged"

# === Валидаторы ===
node ~/.agents/skills/repo-context/scripts/validate-context.mjs --repo . --mode active --strict
node ~/.agents/skills/interactive-architecture-guide/scripts/validate-guide.mjs --entry guide/index.html --repo .
```

### Полезные приёмы управления в Herdr
- **Мышкой потянуть горизонтальную границу HUD:** высота верхней панели сразу пересчитается на следующем `1 Hz` тике — можно расширить до 15 строк посмотреть детали и вернуть обратно до 7 строк.
- **Интерактивные клавиши в верхней панели HUD:** кликни по панели HUD и нажимай `1`–`4` / `Tab` / `←` `→` (переключение вкладок вида, например `Overview` / `Agents` / `Checks`), `h` (скрыть/показать завершённые `✓`), `j`/`k` или `↑`/`↓` (прокрутка), `r` (обновить сейчас), `q` (закрыть HUD).
- **Зум чата на 100% высоты:** `Ctrl+B z` временно разворачивает активную панель Лида поверх HUD (повторное `Ctrl+B z` возвращает HUD).
- **Быстрый прыжок к заблокированному воркеру:** клик мышью по строке с красным статусом `blocked` в левом сайдбаре Herdr мгновенно переносит в нужную вкладку и панель.
- **Удалённый мониторинг (SSH / телефон):** `herdr --remote <host>` или мобильный клиент Herdr сразу показывают токены `$goal`, `$progress`, `$task` из сайдбара.
- **Диагностика статусов агентов:** `herdr agent list` и `herdr agent explain <pane-or-name> --json`.

### Частые проблемы и решения

| Симптом | Причина | Что делать |
|---|---|---|
| Вместо верхней полосы обновился только левый сайдбар | Высота панели `< 28` строк (`min_split_rows` в `config/defaults.json`) | Сделай окно выше или уменьши шрифт; либо передай `--min-rows 22` в `herdr-hud start`. |
| `agy` воркер завис при старте с `agent_not_ready` | Диалог доверия новой папке worktree | Убедись, что запуск идёт с `--settings '{"trustedWorkspaces":["<pwd -P>"]}'` (зашито в `herdr-orchestrate` §4.1). |
| Случайно закрыл верхнюю панель HUD (`q` или закрытием панели) | Панель закрыта вручную | Выполни `herdr-hud start` (или дождись ближайшего sweep Лида) — HUD восстановится с сохранением таймера и стейта. |
| `orch-guard.py verify-branch` выдал `REBASE_REQUIRED` | В `main` уже вмержился соседний юнит | В worktree выполни `git rebase main`, перезапусти `verifyCmds`, затем снова проверь `verify-branch`. |
| Воркер просит поправить `gates.md` или `spec.md` | Защита `IMMUTABLE_MODIFIED` | Воркеры не правят спеку и гейты во время билда; изменения вносятся только Лидом или на этапе `repo-context fold`. |

---

## Связанные документы в репозитории

- [Корневой README](../README.md)
- [skills/repo-context/README.md](../skills/repo-context/README.md) и [SKILL.md](../skills/repo-context/SKILL.md)
- [skills/herdr-orchestrate/README.md](../skills/herdr-orchestrate/README.md) и [SKILL.md](../skills/herdr-orchestrate/SKILL.md)
- [skills/herdr-hud/README.md](../skills/herdr-hud/README.md) и [SKILL.md](../skills/herdr-hud/SKILL.md)
- [skills/interactive-architecture-guide/README.md](../skills/interactive-architecture-guide/README.md) и [SKILL.md](../skills/interactive-architecture-guide/SKILL.md)

# Voice fleet (lite)

Локальный **роевой workflow** для Cursor Multitask: один parent (капитан) + crew subagents + локальный дисковый backlog. Не firstmate — только то, что нужно для Voice monorepo.

## Файлы

| Файл | Назначение |
|------|------------|
| `tmp/fleet/backlog.md` | Живой backlog: queued / in flight / captain hold / done; локальный state, не коммитить |
| `tasks/TEMPLATE.meta` | Шаблон мета-задачи |
| `tmp/fleet/tasks/T-*.meta` | Одна строка = одна задача; локальный state, не коммитить |

## Когда использовать

- 2+ параллельные задачи (разные сервисы, Flutter + backend, design + code).
- Нужно помнить «что ещё летит» после compaction или новой сессии без загрязнения git.
- Параллельный **код** — через **treehouse** (skill `.cursor/skills/treehouse/SKILL.md`).

## Капитан

Parent agent в Multitask:

1. Читает skill `.cursor/skills/voice-fleet-captain/SKILL.md`.
2. Делегирует через **Task** на `.cursor/agents/voice-*.md`.
3. Обновляет `tmp/fleet/backlog.md` и `tmp/fleet/tasks/<id>.meta`.
4. Не монополизирует код на несколько сервисов в одном потоке.

## Treehouse

Пул worktree в репо: `treehouse.toml` (`root = "."`). Один crew ↔ один path. См. skill `treehouse`.

## Git

Коммиты и PR — skill `voice-git-workflow`. Worktree: commit → push → PR → merge → `treehouse return`.

## Nightly CI triage (утренний потребитель)

- Владелец: капитан флота / дежурный агент. После ночного `schedule` CI (02:00 UTC) запустить `python3 scripts/ci/nightly_triage.py`.
- Капитан читает отчёт и проверяет, что у каждого red вне карантина и зарегистрированных residuals есть задача в TTenrec: скрипт создаёт `CI-NIGHTLY-<JOBSLUG>` или комментирует уже открытую.
- `--dry-run` — только чтение GitHub, без вызовов TTenrec; `--run-id <id>` — разбор конкретного run.
- Секции `Quarantined, not validated` и `Known residuals` — еженедельная ревью: карантин должен оставаться валидным, residual — зарегистрированным.
- Каждая строка в `Data gaps` — блокер: закрыть до следующего утра.

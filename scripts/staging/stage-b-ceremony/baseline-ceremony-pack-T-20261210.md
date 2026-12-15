# Пакет процедуры: новая baseline-authority (`VERIFIED_GATED_TARGET_BASELINE`) — ⛔ HALT / ВЕРДИКТ «НЕВЫПОЛНИМО»

Дата подготовки: 2026-12-10. **Обновлено 2026-12-13: HALT (итог static-trace + probe #4).**
Deploy base T = `c8e0c8c89e8ebbdcece01bbba787077c92793e5e`.

Статус: **СТОП.** Санкционированная цепочка `guarded refresh → prepare → apply → Stage-C → app-only dispatch`
**структурно невыполнима на T.** Stage-B упал и не пройдёт ни при каком параметре / режиме / адаптации runner-а.
Owner-команды Stage-B / Stage-C **НЕ выдаются**. Кластер сохранён, данные STG целы, ноль мутаций.

> Этот документ **заменяет** прежнюю редакцию (2026-12-10, §5 «выполнить новую baseline ceremony»).
> Та рекомендация признана тупиковой: она упиралась в literal-22 гейт верификатора (см. §1, гейт d).

---

## 0. ВЕРДИКТ

Source на T рендерит **24 Deployment**. Замороженный baseline ceremony-пайплайн (compiler / normalize /
verifier) запинен на **Oct-15 `stage.snapshots` = 22 имени** (checkpoint `bfa1426b…`). Коллизия 24-vs-22
обеспечивается **четырьмя независимыми fail-closed гейтами** в трёх разных слоях; ни один нельзя удовлетворить
без мутации замороженных исторических документов или замороженного кода верификатора (оба запрещены).
**Итог: unsatisfiable. Маршрут runner-adaptation закрыт. HALT.**

## 1. Четыре гейта (точные якоря; все проверены по коду 2026-12-13)

**Гейт (a) — compiler enrollment.** `compiler.py:313`
`if name not in enrolled:raise Blocked('rollout_compile_unenrolled_deployment')`.
`enrolled` = `list(stage.snapshots)` (stage-b-runner.py:173) = 22 имени; T рендерит 24.
Unenrolled(3): `voice-admin`, `voice-gameintegration`, `voice-p3-principal-jwks`.
→ **ЕДИНСТВЕННЫЙ эмпирически достигнутый сбой** (prepare2, 2026-12-12). Остальные гейты — static (ниже не достигнуты).

**Гейт (b) — image pins.** `compiler.py:316-321` (на каждый container), сбой `:318-319 rollout_compile_image_unpinned`;
итоговая инвентаризация `:323 used_images!=images`. Runner строит `images` только из `stage.snapshots`
(39 ключей = old_images 41 − 2 HUB-ключа). Картинки 3 extras в этот map не входят → unpinned.
(Static; лежит ниже гейта (a).)

**Гейт (c) — normalize snapshots-membership.** `normalize.py:116-117`
`if kind=='Deployment' and (name not in stage.snapshots or uid!=stage.snapshots[name]['metadata']['uid']):raise Blocked('rollout_target_deployment_unenrolled')`.
3 extras **не входят** в замороженный 22-snapshot baseline → отклонены.

> **КОРРЕКТИВКА (probe #4 §C, 2026-12-13).** Ранняя формулировка «extras ни live, ни в snapshots» — **неверна**.
> Extras **существуют live** (replicas=1, валидные UID: gameintegration `df5a0457`, p3-principal-jwks `d71f4f29`,
> admin `e84f2e89`), поэтому sub-check живого существования `normalize.py:112/:114` для них **проходит**.
> Сбой — **исключительно** snapshots-membership `:116-117`. Вывод гейта (unsatisfiable) не меняется,
> но evidence теперь точен: коллизия — не «phantom-ресурсы», а **реальный дрейф кластера** beyond frozen Oct baseline.
> (Static; normalize не достигнут, т.к. гейт (a) роняет раньше.)

**Гейт (d) — verifier literal-22. НЕОДОЛИМО.** `operator_retirement.py:1251` и `:1265`
`:1251 if name not in snapshots or name==HUB:fail()`;
`:1265 if len(result)!=22 or set(result)!=set(snapshots) or used!=target['images']:fail()`.
Литерал `22` **зашит в код**. Даже **свежий** baseline с ≠22 Deployment провалит `len(result)!=22`.
Обеспечен **3×**: runner prepare (:219), runner apply (:351), verifier (:1379/:1401).
Ни один параметр / свежий capture / адаптация runner-а его не обходят.

**Ось authority (почему monitor-terminal не закрывает Stage-C).** `operator_retirement.py:1228`
`set(authority['images'])!=set(source_authority.IMAGE_NAMES)`; `IMAGE_NAMES` = **ровно 24** имени
(`source_authority.py:31-33`; `voice-p3-principal-jwks` туда **не входит** — nginx / foreign-container fallback :1260-1261).
Oct-15 monitor-terminal authority содержит **23** картинки → `:1228` fails сегодня.
Это корень banned-rerun (`docs/audits/2026-11-20-lan-retirement-authority-drift.md`) и причина, почему
Stage-C closer (требует baseline-reference terminal, successor-audit fact 5) **gated**.

## 2. Evidence (2026-12-13, всё read-only)

**Probe #4 — live census ноды (docker-chroot, euid-0 technique):**
- **33** live Deployment. **Все 22 baseline-cohort** deployments: replicas=0, UID+template совпадают с
  blocked-doc snapshots → **mismatches=0**. Baseline-cohort **цел и приподнят (paused); данные сохранены.**
- **3 T-render extras живы при replicas=1** (созданы 2026-09/10): `voice-gameintegration` `df5a0457`,
  `voice-p3-principal-jwks` `d71f4f29`, `voice-admin` `e84f2e89`. → Кластер **эволюционировал** beyond frozen 22.
- Ещё **8** live deployments вне snapshots и вне T-render: nats/postgres/redis-exporter, `voice-clamav`,
  `voice-federation`, `voice-gateway-principal-public`, `voice-livekit`, `voice-redis`.
- marker `voice-nats-generation`: uid `cbafb90c`, rv `4817027`, data `knownRolloutOperation=0e2…`,
  `generation=r20260930a4`, `dataPVC=voice-nats-jsdata-d20261014a83c5bdb`.
- `installed/inbox` и `installed/processing` **пусты**; `active-release.json` **отсутствует**;
  `checkpoint.json` sha = `bfa1426b…` (цел); build-dir содержит `parameters.json`+`source` (остаток prepare2 →
  mkdir-collision при re-run).

**Monitor-terminal pin consistency — ПОДТВЕРЖДЕНО.** Checkpoint `bfa1426b…` `operator_media_abort` =
{schema `voice-media-target-monitor-reference-v1`, `blocked_sha256 cf937983…`, `progress_sha256 06116fb3…`,
`snapshot_sha256 157ae4eb…`}. Эти sha **совпадают с константами верификатора**:
`MEDIA_FAILED_MONITOR['operator-media-target-monitor-blocked.json'].sha256` = `cf937983…` (:1119-1120),
`MEDIA_FAILED_MONITOR['operator-media-target-gateway-progress.json'].sha256` = `06116fb3…` (:1115-1116),
`MEDIA_ABORT_CHECKPOINT` = `157ae4eb…` (:895). Значит live-checkpoint — это **распознанный** Oct-15 monitor
terminal; но его 23-image authority проваливает `:1228` (см. §1, ось authority).

**Citation chain — ЗАМКНУТА.** `git diff c8e0c8c8..0ee71811 -- scripts/staging/nats-rollout-preservation/` =
**EMPTY** → preservation-скрипты worktree HEAD (`0ee71811…`) байт-идентичны T. Вместе с эмпирическим сбоем
prepare2 на `:313` и binding byte-check runner-а (`stage-b-code ff04a6f7…`) — все цитируемые строки валидны для T.

## 3. Коррекция scope аудита 2026-11-21 (review-level finding)

Successor audit fact 3 (`docs/audits/2026-11-21-lan-reviewed-baseline-successor.md`, :43-54) утверждает
«satisfiable baseline-reference branch». **Однако** эта ветка покрывает **только ось authority-images**
(`:1228` динамический `IMAGE_NAMES`=24) и явно относит `p3-principal-jwks` к «outside the 22». Он **никогда
не рассматривал** workload-axis коллизию (`:1251/:1265` literal-22 vs 24-Deployment render). Вывод аудита
«branch satisfiable» валиден **только в пределах оси картинок** и **не выживает** workload-axis анализ.
**Это finding, который эскалируется owner-у** (не тихий патч верификатора).

## 4. Почему никакой маршрут не работает

- **Runner-adaptation (расширенный enrolled/images):** пройдёт гейты (a)/(b), но упрётся в
  **неподвижные (c)/(d)** — normalize `:116-117` и verifier `:1251/:1265` проверяют против **frozen
  `stage.snapshots` (22)**, независимо от параметра `enrolled`. Закрыт.
- **Свежий baseline (≠22 snapshots):** verifier literal-22 `:1265` (`len(result)!=22`) провалит **любой**
  размер ≠22. Закрыт без изменения кода.
- **GIS first-install:** `isolate_gis_first_install` (compiler.py:44-85) сужает до GIS-пары и чистит actions;
  `exclude_gis_first_install_from_generic_apply` (:87-100) ставит `pack['manifests']=[]` → templates ≠ 22;
  runner не зовёт `normalize_first_install`. Несовместимо.
- **Subset deploy (R2) — ОТВЕРГНУТ как unsound:** `rendered_source` (compiler.py:102-144) рендерит
  SOURCE_MANIFESTS безусловно; режим `images-only` отклоняется verifier-ом `:1229` (mode должен быть app-only);
  ручная YAML-фильтрация ломает authority-привязки `source_files`/`source_hashes` (runner :138-140, verifier
  :1234) = fabrication source. **Не делать.**

## 5. Маршруты для owner-решения (эскалация)

- **R1 — repo-side fix PR** (data-driven workload-axis pins / expanded-baseline ceremony): literal-22 `:1265` →
  `len(snapshots)` и т.п. Это **major frozen-verifier semantics change**, требует **отдельного review + явной
  авторизации**. **В рамках этого deploy НЕ выполняется.**
- **R2 — subset deploy:** ОТВЕРГНУТ (§4, unsound).
- **R3 — оставить staging frozen до решения owner-а:** кластер безопасен, данные целы, ноль мутаций.
  ← **Рекомендуемый default на сейчас.**
- **R4 — read-only audit**, действительно ли app-only путь `staging-deploy.yml` независим от preservation
  checkpoint state (противоречит документированному gating). **Без аудита не действовать.**

## 6. Явно (HALT)

- **НЕ выдавать owner-у команды Stage-B / Stage-C.** Санкционированная цепочка остановлена на Stage-B.
- Ассистент **не** запускает sudo, **не** мутирует кластер, **не** патчит verifier/compiler/normalize,
  **не** мутирует frozen-документы, **не** редактирует code без явной авторизации.
- За время всей подготовки и верификации: **ноль мутаций кластера; данные STG целы; TT claim held.**
- Токен (`/tmp/stage-b-token` на ноде + локальная копия) **пока остаётся на месте** — задача не в финале
  (ожидает owner route decision); удалить только в самом конце.
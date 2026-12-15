# Voice Project Instructions

Voice is a Discord-like messenger with voice chat and built-in matchmaking. Product and feature details must come from this repository only. Do not invent missing behavior; if the docs do not define something, ask the user or record the gap where appropriate.

## Sources Of Truth

| Need | File |
| --- | --- |
| Vision, audience, matchmaking | `docs/PROJECT.md` |
| Feature catalog and details | `docs/FEATURES.md`, `docs/features/` |
| Glossary: chat, channel, space, account, etc. | `docs/GLOSSARY.md` |
| Services, boundaries, contracts | `docs/MICROSERVICES.md`, `docs/microservices/*.md` |
| Database and Redis inventory by service | `docs/DATA_STORES.md` |
| Data model rules: IDs, cross-service references, common fields | `docs/DATA_MODEL.md` |
| Cross-cutting technical requirements: JWT, rate limits, WS/reconnect, push, voice | `docs/ARCHITECTURE_REQUIREMENTS.md` |
| SLO, degradation, releases, DB migrations | `docs/OPERATIONS.md` |
| Environments, deployment, CI to staging/prod | `docs/DEPLOYMENT.md` |
| Tests, local checks, CI composition | `docs/TESTING.md` |
| Git, branches, PR, process | `docs/CONTRIBUTING.md` |
| Local machine setup (toolchain, hooks, compose) | `docs/DEV_SETUP.md` |
| Repositories, monorepo, protos | `docs/REPOSITORIES.md` |
| Existing code vs planned work | `docs/PLAN.md` (implementation status) |
| Task tracker, WIP, ownership, evidence | TTenrec — `tt` CLI via the `ttenrec` skill |
| Documentation gaps | `docs/TODO.md` |

## File Reading

- Russian documentation is UTF-8. In PowerShell, read Markdown docs with `Get-Content -Raw -Encoding UTF8 <path>`.
- This applies to `.agent/*.md`, `docs/**/*.md`, root `README.md`, and service `README.md` files.
- Avoid plain `Get-Content <path>` for documentation; it may render Cyrillic as mojibake and corrupt understanding.

## Fleet (Multitask / parallel agents)

- Lite fleet workflow: `.agent/fleet/README.md`, local backlog `tmp/fleet/backlog.md`, captain skill `.agent/codex/skills/voice-fleet-captain/SKILL.md`, rule `.agent/codex/rules/voice-fleet-captain.mdc`.
- Crew agents: `.agent/codex/agents/voice-*.md` (gateway, realtime, chat/messaging, go-backend, java-auth, flutter, protos, verify, designer). Cursor mirrors live in `.cursor/agents/`.
- Parallel **code** isolation: treehouse (`treehouse.toml`, skill `.agent/codex/skills/treehouse/SKILL.md`) — one crew ↔ one worktree path; not mixed with Cursor `/worktree` on the same task.
- Delegate bounded, independent work when it improves quality or saves time,
  including review within one service. Read-only reviewers may inspect the
  working checkout; parallel code writers need separate worktrees.
- Start a fleet run with 2–4 bounded PR lifecycle owners. Expand promptly when
  each added assignment is ready now, has a distinct consumer and
  non-overlapping write scope, has a recorded role/model/effort/context
  rationale, and does not contend for a scarce resource or duplicate an active
  investigation. Do not target a raw worker count: capacity may exceed four
  when the dependency graph proves useful parallelism.
- Require a checkpoint from the initial owners before expanding an unproven task
  class or model configuration. Every fleet brief must name one accounting role
  (`planner`, `developer`, `tester`, `auditor`, `ci/integration`), model,
  effort, context source, and checkpoint. Use focused context rather than
  inherited full history.
- A task that produces only a plan, status report, duplicate test run, or a
  disabled foundation without a named activation consumer is not implementation
  WIP. Keep it queued or combine it with its consumer.
- In Codex, use subagent tools for internal work. Create a user-visible task only
  when the user explicitly requests one. Keep inter-agent messages readable.
- Every subagent name (`task_name`) must include its actual model and reasoning
  effort, for example `pr998_gpt6_1_terra_high`. Record both in its brief too;
  do not guess inherited settings or use an unlabelled name.

## Development Workflow

- Before coding, read the relevant `docs/` files from the table and the user task.
- Track implementation tasks, claims, ownership, evidence and continuations in
  TTenrec (the `tt` CLI via the `ttenrec` skill). `docs/PLAN.md` and
  `docs/TODO.md` document feature status and documentation gaps; do not use
  them as a task backlog.
- Keep the main checkout on current `master`: `git fetch origin` + `git merge origin/master` (no rebase). After creating a commit, push it promptly unless the user explicitly asks to keep it local.
- For implementation and behavior-changing fixes, use `tdd-code-workflow` within
  the scope in `docs/TESTING.md`. Its canonical source is
  `.agent/workflows/tdd-code-workflow/SKILL.md`; the portable Codex copy is
  `.agent/codex/skills/tdd-code-workflow/SKILL.md`. Cursor loads a stub from
  `.cursor/skills/tdd-code-workflow/SKILL.md`. Development completion and
  verification decisions belong in that skill, not duplicated here.
- Product design (Penpot mocks, tokens, UX review): Codex profile `.agent/codex/agents/voice-designer.md` and skill `.agent/codex/skills/penpot-voice/SKILL.md`. Visual canon is `docs/design/` + `design/tokens/voice.tokens.json`; do not invent product behavior.
- If the user **explicitly** asks to use that TDD workflow / skill, follow the canonical `SKILL.md` **strictly** (written plan before production code, delegation where the tool supports it, red–green–refactor, review loops, final checklist) — see «Strict mode» in that file and «Явный запрос скилла» in `docs/TESTING.md`.
- For substantial or ambiguous work, write and maintain an ExecPlan following `.agent/PLANS.md`. Plans must be self-contained, tied to repository documentation, and updated as work progresses.
- If the docs have a gap, use `docs/TODO.md` or ask the user. Do not add product behavior without a repository-backed source.
- For the full TDD cycle, exceptions, and source priority, see `docs/TESTING.md`, especially the "Порядок разработки (TDD)" section.

## Autonomy And Skill Precedence

- Treat action requests as authorization to perform the requested work, not
  merely propose it. Preserve earlier authorization; do not ask again for
  read-only investigation or routine, reversible steps within that scope.
- Resolve routine choices from context. Ask a focused question only when missing
  information materially affects correctness, scope, or authorization. Pause
  only dependent work and continue independent authorized work while awaiting input.
- Before a necessary approval request, finish authorized preparation and present
  the concrete result, exact action, and unresolved decision. Obtain any required
  approval before destructive, irreversible, or otherwise unauthorized actions;
  task completion does not grant additional permissions.
- Explicit user instructions override conflicting skill guidelines, subject to
  higher-priority instructions and actual permission boundaries. Do not invent
  approval gates from workflow exceptions.
- If a skill causes a pause or deviation, link the exact `SKILL.md`, quote the
  relevant rule, and distinguish its explicit requirement from your interpretation.
- Treat follow-up corrections as steering the active task. A status question
  does not cancel it; carry progress and remaining work across context compaction.

## DEV/STG Cluster Autonomy (user decision 2026-11-16)

- DEV and STG clusters (Debian server, hosts both `stand`s and TT) are agent-operable without per-operation approval. Ask the user only when root access is genuinely required; everything else must be reachable by the unprivileged user.
- Hard rule: never break the server. The two `stand`s and TT run there; a broken server is a production incident.
- DEV may be wiped or mutated freely; deploy any distributions needed for tests and test them. STG is prom emulation: preserve data (data-preserving rollouts only).
- Before touching a cluster: claim the matching TT resource first (`tt resource acquire`), work under the claim, then release with honest evidence and leave the cluster in a working state for the next agent.

## Architectural Boundaries

- Plan vs code: some services in the repository are stubs or old names. Before judging readiness or estimating scope, read `docs/PLAN.md`. The target service map is in `docs/MICROSERVICES.md`.
- WebSocket delivery belongs to Realtime Service, not Messaging. The event stream uses sequence `s` and `resume`.
- Loading missed messages belongs to REST/API Messaging through Gateway with a cursor per `chat_id`; do not implement this as "catch up everything over WS".
- Auth target architecture is Java (`VoiceAuthService`). Most other documented services are Go. The client is Flutter, including web. Do not move Auth to Go without an explicit user decision.
- Default branch is `master`, not `main`. GitHub repository names use PascalCase. See `docs/REPOSITORIES.md` for monorepo and proto rules.
- Do not expand `docs/` or rewrite the feature structure unless the user explicitly asks. This file should provide navigation and boundaries, not duplicate long specifications.

## Language And Token Use

- Communicate with the user in Russian by default.
- Use English for code identifiers, commands, API names, error messages, commit messages, and standard engineering terms when translation would reduce precision.
- Write internal and cross-agent artifacts in concise English; user-facing communication follows the project/user language.
- Keep terminal output narrow: filter or cap queries, and share no raw CI logs except the relevant failed excerpt.
- Be brief in routine status updates and final answers. Skip filler, greetings, and generic preambles.
- Lead with the result, why it matters, verification, and material limitations.
  Use plain language and active voice. Prefer clear paragraphs; use lists for
  steps or parallel items, without stock phrases or unnecessary headings.
- Report concrete blockers and material uncertainty. Omit boilerplate warnings
  about hypothetical risks and empty risk sections when there is nothing to report.
- `caveman`, `brief`, or `low-token` means terse engineering mode, not weaker reasoning.
- In low-token mode, keep output compact and use `Changed`, `Checked`, and `Risk` when reporting code work.
- For architecture, security, migrations, production incidents, and code reviews, prefer concise but clear explanations over ultra-compressed answers.
- Keep agent memory and rule files compressed: short rules, exact conditions, no repeated policy prose.

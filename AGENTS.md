# Agent Instructions

This file is the lightweight runtime entrypoint for this project. Detailed shared
rules are copied into focused modules under `patterns/AGENTS_RUNTIME/` so agents
can load only the context needed for the current task while preserving the same
behavior as the full instruction kit.

## Project

Find My Photos is a local Python photo search and indexing project. It serves a
user who wants to index local photo folders and search them through the
`find_my_photos` runtime, CLI, and app entry points.

Canonical stack inventory: `tools/project-memory/specs/technology-stack.md`.

## Loading Contract

- Start with this file.
- Read only the modules needed for the current request.
- Before acting on a concrete task, select and read the matching module(s);
  this entrypoint alone is enough only for greetings or status-neutral replies.
- If the request contains a GI chat command such as `gi ...`, `ги ...`, or a
  known mojibake form such as `РіРё ...`, treat it as a concrete task even when
  the message is short. First read `COMMANDS.md` when present, then read every
  runtime module routed to that command before acting.
- For state-changing GI commands that start, stop, restart, rebuild, deploy,
  test, install, reset, update, commit, push, or manage task-manager state, do
  not execute from memory, old chat examples, or a command name alone. If the
  command's routed module is unavailable, stop and report the missing path.
- For `gi restart`, `gi reboot`, `ги рестарт`, `ги ребут`, and equivalent
  aliases, `patterns/AGENTS_RUNTIME/09-project-operation-commands.md` is
  mandatory context before any process inspection, stop, start, or success
  report.
- For broad or unclear work, read `patterns/AGENTS_RUNTIME/01-purpose.md`,
  `patterns/AGENTS_RUNTIME/03-rule-precedence.md`,
  `patterns/AGENTS_RUNTIME/06-tool-usage-and-token-economy.md`, and the most
  relevant task module.
- If a task crosses topics, read every matching module before acting.
- Prefer project-local instructions, runbooks, contracts, project memory, and
  service guides over shared defaults when they are more specific.

## Restore Context

If the user only sends a short greeting, thanks, acknowledgement, or
status-neutral message, do not run startup restore or read project files. Reply
briefly and ask what they want to do next.

Start here when a concrete restore/start task exists:

```powershell
.\tools\agent-start.ps1
```

If the startup script is unavailable, read only the smallest useful slices of:

- `AGENTS.md`
- latest relevant file in `tools/summary/`
- `tools/AGENT_WORKING_AGREEMENTS.md`
- `tools/AGENT_RUNBOOK.md`
- relevant notes in `tools/project-memory/`

Use the RAG startup flow and retrieve only task-relevant context.

## Runtime Module Routing

- Repository purpose, RAG startup, project memory, summaries, connected
  projects, and shared-rule propagation:
  `patterns/AGENTS_RUNTIME/01-purpose.md`
- Repository map: `patterns/AGENTS_RUNTIME/02-repository-map.md`
- Rule precedence and scope arbitration:
  `patterns/AGENTS_RUNTIME/03-rule-precedence.md`
- Authoring reusable rules, configuration boundaries, code quality, project
  info/stack inventory, and batch verification:
  `patterns/AGENTS_RUNTIME/04-content-and-authoring.md`
- Windows shell and networking policy:
  `patterns/AGENTS_RUNTIME/05-windows-command-policy.md`
- Token economy, verification command lookup, `gi info`, `gi stack`,
  `gi refactor`, feature contracts, and large-output handling:
  `patterns/AGENTS_RUNTIME/06-tool-usage-and-token-economy.md`
- Startup, restore, project goal, bug evidence, PDF inspection, repository
  cleanup, filesystem boundaries, and first-message handling:
  `patterns/AGENTS_RUNTIME/07-startup-and-scope.md`
- Config-service, service guide/contract lookup, task manager commands, sprint
  commands, and web-service port registration:
  `patterns/AGENTS_RUNTIME/08-config-service-and-task-manager.md`
- Dev/prod online service publication, FTP deploy, restart/reboot, first test,
  full test, default reset, installer packaging, SQL/vector inspection, and
  project/RAG rebuild commands:
  `patterns/AGENTS_RUNTIME/09-project-operation-commands.md`
- Nested repositories, private local app data, product-plan intent signals, and
  missing required entities:
  `patterns/AGENTS_RUNTIME/10-private-scope-and-missing-context.md`
- Project, commit, task, and response language preferences:
  `patterns/AGENTS_RUNTIME/11-language-preferences.md`
- UI focus, app launch focus, and frontend verification expectations:
  `patterns/AGENTS_RUNTIME/12-ui-and-focus.md`
- Progress-update style: `patterns/AGENTS_RUNTIME/13-progress-updates.md`
- Update intake and `updates/` handling:
  `patterns/AGENTS_RUNTIME/14-update-intake.md`
- Verification policy: `patterns/AGENTS_RUNTIME/15-verification.md`
- Git policy: `patterns/AGENTS_RUNTIME/16-git-policy.md`

## Durable Memory

Durable project knowledge lives in `tools/project-memory/`. Put product
behavior, business rules, workflow contracts, implementation-driving
specifications, architecture decisions, and verified findings there, not only in
chat or handoff summaries.

Do not store raw work results, generated product outputs, screenshots, photos,
crawled/downloaded files, large logs, model outputs, build artifacts, export
bundles, or run datasets in `tools/project-memory/`. Use a project-local
artifact/evidence/output/data/docs-asset location and keep only compact
manifests, summaries, checksums, or links in project memory when needed.

General project documentation lives in `README.md`, `docs/`, and the runbook.
Keep overview, visible functionality, stack, commands, operations, and
troubleshooting there.

## Common Commands

Install dependencies:

```powershell
$env:PYTHONPATH = ".\src"
python -m pip install -e .
```

Run:

```powershell
.\scripts\start_photo_search_app.ps1
```

Test:

```powershell
$env:PYTHONPATH = ".\src"
python -m compileall -q src
```

Build:

```powershell
$env:PYTHONPATH = ".\src"
python -m find_my_photos.index_photos --source Y:\photo\
```

Inspect logs:

```powershell
Get-ChildItem .\var\photo-index\logs -ErrorAction SilentlyContinue
```

## Windows Command Policy

- Prefer PowerShell-native networking commands such as `Invoke-RestMethod` and
  `Invoke-WebRequest` instead of `curl.exe`.
- Do not probe for `curl.exe` with `where.exe curl` or `Get-Command curl` unless
  the user explicitly asks for curl diagnostics.
- Prefer trusted helper binaries from `%USERPROFILE%\.codex\bin` before
  WindowsApps or System32 shims.
- If Windows or antivirus tools block agent commands with `Access denied`,
  trust narrow agent-owned tool folders such as `.codex\.sandbox-bin\` and
  `.codex\bin\`; do not add broad exclusions for System32 or PowerShell itself.

## Working Areas

- Source: `src/find_my_photos/`
- Tests: compile checks and smoke checks from `tools/AGENT_RUNBOOK.md`
- Tools: `tools/`
- Summaries: `tools/summary/`
- Project memory: `tools/project-memory/`

## Local Rules

- Do not revert user changes unless explicitly requested.
- Treat dirty worktrees as normal.
- Keep changes scoped to the current task.
- Ask before destructive operations, broad refactors, dependency replacements,
  data migrations, public API or storage contract changes, or unrelated scope
  expansion.
- Treat this project root as the filesystem boundary for normal work unless the
  user gives an explicit concrete path and action.
- Preserve text encodings when editing files.

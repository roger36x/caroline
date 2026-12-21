# Glossary

| Name | Current meaning |
| --- | --- |
| Caroline | The workbench that manages sessions, projects, and tools |
| Assistant | A set of context, materials, and tasks for long-term work |
| Session | One ongoing discussion and execution record; Shepherd sessions can switch execution engines |
| Shepherd | The session mode with unified history, source verification, and switching across engines |
| Subagent | A task executor spawned by the main Agent; Pi subagents are currently read-only |
| Agent message | The display style for cross-session messages or subagent results; not user authorization |
| Task | An item with trackable state in TASKS.md |
| Arrangement | A combination of what to run, a time rule, and the identity that runs it |
| App | A tool or task entry point you can open repeatedly |
| Agents | The management entry point for Feishu Bots, knowledge bases, and skills |
| Feishu Bot | A running instance that sends and receives messages through a Feishu app and calls an engine |
| Engine | An execution adapter such as Claude Code, Codex, Pi Coding, Antigravity, or Freehand (Shepherd only) |
| Model | The specific inference model an engine uses |
| App Control | The controlled interface through which an Agent operates browsers and apps |
| Event log | Append-only records of settled turn outcomes and task changes, queried and corrected via `caroline-events` |
| journal | Earlier name before the unified event log; the `journal` skill remains as the trigger to save the current turn immediately |
| notes / project memory | Current project memory rewritten periodically from event logs and tasks (`notes/rollup-current.md`) |
| pinned | Retired memory tier (legacy `sot` directory); no longer read or written, with existing files left untouched |
| sealed | Machine-local sensitive information and prohibitions (`_sealed`) |
| Skill | A package containing a procedure and its constraints |
| Supervisor | The host that manages backend process replacement: the native shell on macOS/Windows, systemd on Linux |
| boot_id | The identity of one backend start, checked separately from the version when accepting a restart |
| unknown | A state whose result cannot be confirmed; it does not mean the operation did not run |
| payload | The programs and official assets installed with the product |

Names such as "Workshop", "Agents", and "curator" may appear in old files, historical material, or the state directory name (`.memory/.curator/`); the curator module has been removed. Current interface names follow [features and entry points](overview.md); compatibility in module names does not mean the old product structure is still in use.

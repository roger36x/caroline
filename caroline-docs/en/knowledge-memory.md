# Knowledge, skills, and memory

Knowledge provides citable material, skills provide procedures, and memory restores project background. Each has its own entry point and way of being maintained.

## Knowledge and skills

"Agents → Knowledge" manages knowledge connections. Git knowledge bases are maintained from their registration information for use by every assistant. Caroline shows connection, version, and sync status, while the original content is still maintained on its source platform.

"Agents → Skills" shows installed skills and their sources, and lets you preview marketplace skills before installing them. Skill usage records come from several channels, and the counts cover only calls that can actually be observed; a zero count does not mean a skill was never used.

Before reading external material, confirm that the access path works. Material that goes unused may be unsearchable or not mounted; do not first attribute it to poor quality.

## Project memory

| Content | Purpose | How it is maintained |
| --- | --- | --- |
| Conversation records and event logs | Original evidence, plus facts, decisions, completions, and blockers | The system saves conversations; isolated recap and the task ledger append to event logs (queried via `caroline-events`) |
| `notes/rollup-current.md` | Current project memory | The memory engine rewrites it from event logs and task state |
| `_sealed` | Sensitive information and prohibitions kept only on this machine | Maintained through the `memory` skill and never distributed |

Sessions carry the current assistant's project memory, its update time, and lookup id by default. Original conversations, event logs, and `_sealed` entries are not injected automatically; query event logs and original evidence with `caroline-events query` (or trace task changes with `caroline-events trace --task <task-id>`), and search project memory or `_sealed` with `mem_read.py`. Project memory reflects past records only; it cannot replace live verification and does not grant authorization to act.

Right-click an assistant title in the sidebar and choose "View memory" to open the read-only memory reader. Current project memory uses four sections: **Project context**, **Needs your input**, **Progress and risks**, and **Decisions and constraints** (8,000-character body limit); older records that have not been rebuilt yet remain readable in their previous layout. The lookup id stays at the bottom.

The info-panel button in the top right of a session toggles the right sidebar, collapsed by default and shared across sessions; on phones and narrow windows it opens as an overlay card. Its Memory section displays only the **Project context** section without generating a separate summary, with a "Read full" button for the complete memory.

**Freshness and settled marks.** Next to the title, the memory page shows when this memory was generated and how many newer records are not merged into the text yet. "Could not check for new records" means the event log could not be read this time, so verify against the actual state. These numbers are recomputed each time the page opens.

A "Changes since this version" block may appear before the text. The program uses the event log and task states to tell which pending items are settled and which are uncertain, and flags the matching entries in the text with 〔settled〕 or 〔uncertain〕; the text itself is rewritten at the next update. Use **Reopen** to turn a misjudged item back to open, or **Mark settled** to end one. An item is flagged settled only on explicit grounds: its linked task is done, you confirmed it here, or a round's record points at that item. An item an update removed from the text without grounds does not disappear; it is listed under "Open items not shown in the text".

On the command line, `caroline-events claims --workflow <assistant id>` shows the same, and `--reopen <item id>` or `--close <item id>` records your confirmation.

Project memory is rewritten periodically by the memory engine (about every 5 minutes at most while new records arrive) following Caroline's writing requirements and current interface language (background runs are not added to session lists). Progress, decisions, and user corrections enter event logs first and are then folded into project memory; the main session does not edit conversations, event logs, or project memory directly. Write only machine-local sensitive notes or prohibitions to `_sealed` via the `memory` skill.

**Engine used for rewriting.** By default each assistant uses its own current engine and model, which counts toward that engine's usage; an assistant on an API service or enterprise model keeps using that same connection. To use one fixed model, choose it under **Settings → System arrangements → Engine for project memory**; conversation notes from every assistant are then sent to that model. If an engine is signed out or unavailable, Caroline does not switch to another one: Project memory in the right sidebar shows the reason, and other assistants are not affected. After three failures in a row it retries every 6 hours; changing the engine or choosing **Run now** retries at once.

When this turn's key points must be saved immediately, ask the Agent to request recording through the `journal` skill; the current session does not write log entries directly. Event logs are append-only: use `caroline-events fix` to append a correction pointing to the original entry, and keep reasons for withdrawn decisions.

Do not edit memory files directly or copy them into release packages. The old `pinned` and `fact` tiers, relationship graph, and `curator` module are retired: write commands for retired tiers return a retirement notice, and existing `sot` files stay untouched without being read or deleted.

# Assistants and tasks

An assistant holds the background, reference materials, linked directories, and tasks that a project needs over time. Sessions move work forward inside an assistant, and long-term state is carried by tasks and memory.

## Creating and archiving an assistant

Click "Assistants" in the sidebar, enter a name, role description, and default engine to create one. If you later change the default engine under "Edit assistant", the current conversation uses the new engine from its next turn; history is kept and sub-assistants are unaffected. When working with code, right-click the assistant and add existing directories under "Linked folders"; directories can live outside the assistant folder, and linking never moves files or writes Caroline scaffolding into external repositories. The assistant looks for the projects and code you mention in linked folders first and asks when it cannot find them; link the project folder itself rather than its parent where possible. Folder contents are never sent to the model automatically; they are read only when a task needs them.

An assistant can reference existing sessions. Importing a session only adds a reference; it does not change the session's original working directory, engine history, or ownership. When developing several branches in parallel, select the matching repository and worktree explicitly rather than mistaking the assistant name for a Git branch.

Deleting an assistant moves its registration into **Settings → Deleted assistants** while keeping conversations, its working directory, and memory. From Settings you can restore it or delete it permanently (permanent deletion removes sessions, `domains/<id>`, `.memory/<id>`, and the role description, never linked external folders, event logs, or the task ledger). If the main assistant's registered conversation cannot be found when you create a sub-assistant, the dialog lists that assistant's conversations; choose the original one to relink it and create. Assistant conversations created by older versions can have sub-assistants too: the sub-assistant receives the text and images of up to the 25 most recent turns, without tool execution records, and the main conversation stays as it is. Sub-assistants can be renamed from the sidebar context menu, and cross-session messages label both main and sub-assistant names.

To have one assistant contact another, right-click the other assistant, choose **Copy assistant reference**, paste it into the conversation, and say what to pass on or ask. The copied text contains the assistant name and session ID, never conversation content.

## Task list

The panel and the Agent edit the same `TASKS.md`:

| Marker | State |
| --- | --- |
| `- [ ]` | To do |
| `- [~]` | In progress |
| `- [x]` | Done |

Task details show the task's own lightweight state first: the title is the goal, and `done/next/blocker` record what is finished, the next step, and any blocker; when completion conditions are enabled, acceptance items are shown too, and linked sessions can be opened directly. Task streams split work into stages. Memos are optional supplementary material for longer background, proposals, and reference links; task tracking works without them.

The Agent maintains tasks with `caroline-task create|claim|progress|block|complete|release`. `done/next/blocker` each hold a current snapshot of at most 160 characters; detailed history is recorded into event logs (traceable with `caroline-events trace --task <task-id>`). Edits the user makes in the interface take precedence; on a revision conflict, re-read first and do not overwrite.

The main assistant leads its sub-assistants. It assigns tasks with `--assign <sub-assistant name>`; once a sub-assistant finishes, the task enters "awaiting acceptance" until the main assistant checks and closes it or returns it with missing items. Sub-assistants update tasks only when done or blocked without reporting process. You can still talk to a sub-assistant directly and your requests take precedence; marking a task done in the UI counts as acceptance.

An HTML comment at the end of each line stores the task id, times, task stream, and memo link. Keep existing fields; low-level line edits also check the line number and the original title. The exact fields are in the [task data contract](reference/task-format.md).

A task can explicitly enable [completion conditions and evidence](reference/task-evidence.md): list the commits, tests, deployments, acceptance checks, or artifacts that the requirement calls for. Once enabled, completion conditions must not grow as work progresses; when all evidence is present and there is no next step or blocker, the normal end of a turn can verify and close it automatically. Old tasks do not adopt this pilot automatically.

## Background and state

Put reference materials in the assistant's context entry point, and manage machine-local sensitive constraints through the `memory` skill. Project memory enters the session context automatically to restore background; it cannot replace task acceptance, and "in progress" must not be treated as verifiable progress—state a version, date, or completed count.

More: [Sessions and collaboration](sessions.md), [Knowledge, skills, and memory](knowledge-memory.md).

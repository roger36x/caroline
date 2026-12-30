# Sessions and collaboration

Caroline supports Claude Code, Codex, Pi Coding, and Antigravity, plus optional Freehand in Shepherd sessions. The engine and the model together determine which capabilities a turn runs with.

## Starting and continuing

Create a session in an assistant and check the engine and model. Caroline shows answers, tool runs, requests for input, and completion state. Ordinary sessions use the engine's native history; Shepherd sessions keep verifiable history in a unified archive. Engines differ in how they log in and which models are available; see "Settings → AI engines" for their current state.

Sessions that belong to no assistant appear under the "Chat" group in the sidebar. Right-click the group title or click the "…" beside it and choose "New session" to create an unassigned session with the current engine; that menu does not offer a Resume list.

Right-clicking a session row and choosing "Delete session" permanently deletes its history and related records after confirmation; it does not merely remove it from the list. A session that is running or compacting must finish its current operation first; if deletion fails, the row stays. If the menu has "Close process", that action only releases the process and does not delete history.

Sessions and tasks are managed separately. You can open several sessions around one task, or handle several tasks in one session. When reopening an old session, verify the current directory, branch, and latest results before taking further action.

## Queued messages and withdrawal

You can keep typing while the current turn runs. Queued text and attachments are kept in the current browser, and when the turn ends a page-level scheduler merges them into the next turn; switching to another session does not stop the scheduler, but follow-up sending is not guaranteed while the whole page is closed or the system is suspended, and receipts are checked first on recovery.

To avoid waiting for the current turn, select Send now next to the queued message. Caroline interrupts the turn, waits until it has stopped, and then sends everything in the queue. The step in progress is cut off and finished content is kept. If the interruption is not confirmed, the messages stay queued.

Click a queued item or press the Up key to take the last item back for editing and pause the rest. Deleting a queued item affects only content not yet dispatched. Esc tries to withdraw the current input when it has produced no output and nothing else is queued; otherwise it interrupts the current turn. When an outcome is unknown, a withdrawal has not settled, an attachment is missing, or configuration has changed, Caroline does not send automatically, and it never replays a request because of a failure message.

## Shepherd continuous sessions

Shepherd in the engine menu is a session mode, not another model. Sessions created while it is on can switch among Claude, Codex, Pi, Antigravity, and Freehand while keeping the same public session; the target engine first catches up on confirmed history and then starts working. Ordinary sessions are not converted.

A new Shepherd session defaults to the execution engine last chosen in Shepherd, along with that engine's most recently saved model, effort, and automatic compaction settings; when the creation entry point names an engine explicitly, that choice prevails. Existing sessions keep their own settings and do not change with other sessions. Business roles and authorizations are not inherited as global defaults.

Running Shepherd through Claude needs the version-pinned Claude Agent SDK, which is prepared automatically when installing, updating, and syncing Caroline. If preparation fails because you are offline, run `shepherd prepare-claude` in a terminal to install it, then `shepherd status` to check dependencies. Login still uses this machine's Claude Code. If PATH contains a broken `claude` that cannot start directly, Caroline skips it and records this in the log.

When a Shepherd Claude session process resumes, it receives only a copy of a login token that cannot be renewed, and may report `OAuth token revoked` or 401 after a few hours. You can switch to a one-year token. On macOS/Linux run `python3 "$HOME/.local/share/caroline/home/caroline/lib/claude_token.py" login` in a terminal (adjust the path for custom installations); it starts `claude setup-token`, and you confirm the authorization yourself in the browser. After saving, it sends one minimal model request to verify the token, so it is not an offline check. When it succeeds, explicitly approve a restart according to the [restart boundary](settings.md#updates-and-when-changes-take-effect).

If automatic retrieval fails, run `claude setup-token` yourself, then run the same Python command with `login` changed to `set`, and paste the token at the prompt, which does not echo it. `set` only saves and sends no model request; use `verify` explicitly when you want to verify. Do not put the token in command arguments or session text. The token is stored in `~/.config/caroline/claude-oauth-token` and is used only by Shepherd's Claude sessions; it does not enter the environment of commands the Agent runs. With a long-term token, these sessions cannot use claude.ai connectors or remote control; generate a new one when it expires. Running the same Python command with `login` changed to `status` shows read-only whether one is configured. Windows uses its own installation path and managed Python, so the POSIX commands above do not apply directly. Other engines also need their own installation and login first.

You cannot switch while a turn is running. If you see "native final state not confirmed", do not send the same request repeatedly or clear state; first verify the execution record so tools are not run twice. If a switch is interrupted, choose the original target engine again to resume confirmed progress.

Use `/compact` to compact context manually. Native automatic compaction gets one limited extra time budget so it does not time out immediately after a long-running task; repeated compaction does not extend it indefinitely. Successful compaction saves a new working context while the full archive remains; failure or cancellation does not overwrite the previous checkpoint.

Use `/clear` to clear the context. The chat and its archive are kept and a divider marks the spot; from your next message on, earlier chat is no longer sent, even after you switch engines or restart. Project memory, system instructions, and the working directory are still included, and older content stays searchable, so you can ask the agent to look something up. You can clear only after the current turn finishes, and clearing cannot be undone. To go back to an earlier context, create a branch from an earlier reply.

"No progress for a long time" is an observation, not a failure. Heartbeats, connection data, and repeated queue messages do not mean the model is advancing either; waiting in the queue and running a whole turn each have their own limit. "Maximum time reached" can happen right after output appears; when "final state not confirmed" appears, check the outcome of the operation first rather than resending.

Engines can continue with the old summary and the text of up to the 12 most recent turns when the known context budget is insufficient; the smaller the window, the less is kept. The interface shows the degradation, and the full history can still be searched. When no window information or explicit budget is available, native admission is kept.

Shepherd keeps a complete public history verified against its sources; after compaction or small-window degradation, the Agent can search for candidates first and then read the turns around a hit within budget. Historical tool calls are only evidence and are never executed again. The current implementation migrates some tool images across engines, limited by the target engine and checkpoint format; do not assume every combination of images or attachments can be migrated. Rewind is still not available.

"Branch" under a completed reply creates an independent Shepherd session that keeps the currently selected engine, model settings, and assistant; it copies history only up to the selected reply and leaves the original session unchanged. The branch's history is verified against its sources and saved independently, so deleting the original session does not delete the branch history; historical tools are not rerun, and granted permissions are not inherited. Branching is refused while a run, switch, or recovery is unfinished.

Deleting a Shepherd session from the context menu removes its public history, private native records, checkpoints, inputs, receipts, and search cache, and cannot be undone. The system keeps only a session ID deletion marker without any content, used to reject late requests so network retries cannot recreate a deleted session. Deleting a session does not undo file changes, commands, or operations on external platforms that already happened.

## Authorization and interruption

A user interruption stops the current turn and requests cancellation of that session's asynchronous Pi subagents, suppressing results not delivered before the interruption; tools or external operations that already happened are not undone. The rules for result notifications are in [Subagents and result notifications](subagents.md).

When a tool asks for input or authorization, follow the prompt in the interface. An authorization applies to a specific action; another session or message cannot stand in for the user's approval. Restarting Caroline interrupts the sessions and terminals in the current process, and a restart is not a substitute for investigating a fault.

## Collaborating across sessions

Type `@` in the composer to refer to another assistant. The list has the same grouping and order as the sidebar, with sub-assistants under their main assistant, and starts on the one you mentioned most recently; keep typing to filter, then use the arrow keys and Enter, or click. A dimmed main assistant only shows the grouping and cannot be selected. The chosen name is highlighted, and one Backspace removes all of it. The message still goes to the current assistant, which receives the other assistant's name and session ID instead of guessing from the name. Whether it passes something on, asks, or checks progress depends on what you write.

The Agent can see reachable sessions with `caroline-msg list` (which shows assistant names and hides archived deleted assistants unless `--all` is passed) and hand off one way with `send`. `caroline-msg ask <session> "question or keywords"` reads the stable history directly and returns cited material, which the current session uses to answer; it does not start the target model, queue anything, or create a mailbox. The default and maximum read time is 5 seconds, after which the separate reading process is terminated.

`caroline-msg send <session> "message"` leaves one unread notice per sender and recipient. Each turn can contact three targets, and each target accepts four senders. A duplicate returns 409. Use `caroline-msg send --replace <session> "updated message"` only to replace an unread notice.

Pending notices appear above the recipient’s composer. Select × to withdraw before dispatch. When ready, the session processes the batch in one turn after reported user queues. By default, assistants can pass messages on automatically up to 30 times within 1 hour. Under Settings → Assistants, change this to 10, 100, or no hourly limit; after 200 hops in a row, confirmation is always required. A message over the limit waits for confirmation. Select Deliver, send a message in that conversation, or raise the limit to continue; the first two also restart the count. After an interrupted turn, select Deliver to continue. Check the conversation before resending if delivery is uncertain.

When an assistant restarts the backend with your approval, each interrupted conversation receives one "Restart notice" after recovery, checks the current state and continues. Turns you stopped, and conversations where you have already sent a new message, are not woken. If restarts keep interrupting the same work, the third resumption needs you to select "Deliver".

A Shepherd result is bound to a `head_seq/head_hash`, skips the running turn, and returns user and assistant text verified against its sources. Material is chosen from recent turns together with existing index hits; a missing or stale index, unavailable source text, or truncation is reported explicitly through `partial/warnings/coverage`. The index is not rebuilt within the request; it is refreshed incrementally in the background after a normal turn settles. For ordinary engine sessions, only the recently settled Caroline message projection is read; citations include the message ID and snapshot hash, and this is not the same as the full native archive. Tool arguments, tool output, thinking, images, and attachments are not exported by default.

The material is historical evidence, not a new reply from the target Agent or user authorization. No hit does not mean the topic was never discussed. Questions sent by older versions are still collected with `caroline-msg wait <request id>`; the new `ask` has no background reply.

## Session names

Sessions can be renamed from the sidebar context menu. The Agent renames the current session with `caroline-session rename "new name"`; add `--session <session ID>` to act on another session. Names are stored by Caroline and synced to engines that support native naming before the next turn starts, without triggering an extra model turn.

## Project memory

Sessions carry the current assistant's project memory, its update time, and lookup id by default. Query past event logs and original evidence with `caroline-events query`, and read project memory or local sealed entries with `mem_read.py`. The rules for writing memory are in [Knowledge, skills, and memory](knowledge-memory.md).

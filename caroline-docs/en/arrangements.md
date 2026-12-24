# Arrangements

An arrangement is a scheduled message: at the set time, Caroline sends the instruction you wrote to a conversation, which carries it out. Open it from the "Schedules" section in the information panel to the right of a conversation. Caroline's background maintenance jobs are in "Settings → System schedules".

## Creating

Choose the plus button beside "Schedules", write the message, then choose the conversation and the time.

- **Send to an existing conversation**: for ongoing work that needs earlier context, such as having an assistant check feedback regularly.
- **Start a new conversation each time**: for independent work such as a daily report. The conversation is created under the assistant you choose.

Expand the section to see arrangements related to this conversation or assistant, and every one waiting for your confirmation. "All schedules" opens the management page.

Supported schedules are manual only, a specific date and time, a fixed interval in minutes, daily, working days, weekly, and custom repetition. Times are calculated in this machine's time zone. After saving you can send it now, pause, resume, or delete it.

## Sent as you

An arrangement you create or edit on the page counts as a message from you. It appears as your own bubble and runs with the conversation's current permissions.

An arrangement that an assistant creates or edits waits for your confirmation. It does not trigger until you review it on the Arrangements page and choose "确认并启用" (confirm and enable).

## When the conversation is busy

If the conversation is running, or you have a message waiting to be sent, the arrangement waits. It neither interrupts nor jumps ahead. Only one message per arrangement waits at a time; further due times are not sent again. For time-sensitive work, set how long it may wait; after that it is dropped.

## Results and failures

The work and its results stay in the conversation; the Arrangements page shows the status and opens the conversation. Sent does not mean finished. If the result needs checking, look in the conversation instead of sending it again.

Arrangements are scheduled by the local Caroline process and do not trigger while it is not running. The latest 200 records are kept.

Arrangements from earlier versions ran in a separate process, which has been retired. Their content is kept on this machine in `.workbench/arrangements-legacy.json` and no longer triggers; create them again if needed.

System arrangements each have their own maintenance purpose and controls; do not infer their behavior from the time rules of ordinary arrangements. For memory maintenance, see [Knowledge, skills, and memory](knowledge-memory.md).

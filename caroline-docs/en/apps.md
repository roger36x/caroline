# Apps

The Apps page manages tools you can open repeatedly. "All / Official / Local" on the left filters by source; the official list and entries created by the user are maintained separately.

## Current official tools

| App | Purpose |
| --- | --- |
| Memo | Keep work notes |
| Excalidraw | Draw diagrams |
| Reader | Read local ebooks and PDF documents |
| Terminal | Run commands and interactive operations |
| Browser | Open web pages |
| Monaco IDE | Edit files |
| File browser | Read-only file preview |
| TaskNote | Organize plain-text tasks |

These 8 items come from the current official list; whether a tool is usable still depends on local dependencies, permissions, and the current version.

TaskNote keeps the app identifier and task data of the former TaskPaper; its current icon is a warm white paper background with three small red check marks.
Timeline has been removed from the official app list; this does not delete Feishu event data or stop the sync service among the system arrangements.

## Reader

Reader imports and renders local EPUB, PDF, MOBI, AZW3, and TXT files with a local bookshelf, table-of-contents navigation, paged or scrolling views, and light, dark, or sepia themes. Books and reading progress stay on this machine and are not uploaded externally.

## File browser

Opening a file from a session link or artifact previews documents, code, images, and web pages, with line-number jumping, relative document links, relative image path resolution in Markdown previews, "Open in app", and "Save as". Directory trees are no longer shown here; use Monaco IDE for folder browsing and editing. Folders in the artifact list expand in place; select a file to open it. Each folder shows up to 100 items. Folders with an `index.html` still open that page directly.

## Memo formatting

Selecting text in Memo reveals toolbar buttons for bold, heading, italic, underline, and strikethrough; clicking again toggles the style off. The heading button switches between heading level 2 and body text. With no selection, inline styles apply to newly typed text. Standard formatting and undo/redo shortcuts work; memos in Recently Deleted are read-only.

The to-do button turns the current line, or every selected line, into a to-do; press it again to return to plain text. Typing `[]` and a space at the start of a line also works. Click the checkbox to complete an item: the text is dimmed and struck through and stays where it is; click again to reopen it. Converting removes a leading "- ", and a line that is already fully struck through becomes a completed item. To-dos are stored as `- [ ]` and `- [x]`, so assistants can tell them apart. Nested to-dos are not supported yet.

## Monaco IDE: opening folders

Click **+ → Open folder…** beside the top project tab. Desktop apps on macOS and Windows open the native folder picker; web browsers prompt for an absolute path on the Caroline host. You can also press `⌘O` (macOS) or `Ctrl+K`, `Ctrl+O`.

Opened folders act directly as a project root without creating an assistant or writing project config. Existing assistants and repositories remain available from the `+` menu. Unsaved changes prompt for confirmation before switching or closing.

## Local apps

A local app can be an HTML tool or an Agent task entry point with parameters. A task entry point collects parameters and starts a run; it does not run automatically at a fixed time, and scheduled needs are managed in Arrangements.

When updating an existing app, keep its stable identifier to avoid registering it twice. Before deleting an entry, confirm whether its related material is still used by other work.

## Sharing and control

Caroline apps are reusable entries. When statistics pages, dashboards, or presentation material need to be shared, build a standalone page and obtain a preview link through the publishing flow; publishing needs authorization.

Whether an Agent can operate an app depends on its declared capabilities and control interface; embedding it in Caroline does not open every operation automatically. See [Browser control](browser-control.md) and [Extending and contributing](extend.md).

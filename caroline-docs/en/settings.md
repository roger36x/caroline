# Settings and updates

The settings page brings together this machine's environment and management entry points. It uses the same sidebar and content layout as Arrangements, Apps, and Agents.

| Setting | What it manages |
| --- | --- |
| Appearance and behavior | Display and interaction preferences |
| AI engines | Installation, login, model-related configuration, and status |
| Subscriptions | Native sign-in and subscription status |
| API services | Managed connections, models and usage-based billing |
| Enterprise access | Work account status, supported engines and model catalogs |
| Network and proxy | Windows connection method, proxy address, and port; see [Network and proxy](network-proxy.md) |
| Browser control | Configuration for the browser and Agent operations |
| Phone connection | Connect to Caroline over trusted Wi-Fi or Tailscale by scanning a code or copying a link |
| Work tools | Installation and login status of tools such as lark-cli |
| Assistants | Set the automatic hop limit between assistants; restore deleted assistants or permanently remove their sessions, working directories, and memory |
| System arrangements | Background jobs that run with Caroline, their status, and the engine used for project memory |
| First-run setup | Rerun the environment and login checks |
| Token usage | Local model usage by date, assistant, and session |
| Task statistics | Statistics on task states |
| Debug | Debug information and the entry point to logs |

Token usage reads the provider usage returned by each engine and stores only numbers, times, engine, model, and attribution identifiers locally; it does not copy prompts, reply text, or tool arguments. Statistics can be drilled down from date to workflow, session, and individual turn; after a session is deleted its attribution is no longer shown, an anonymous total is kept, and session text is not restored. Usage from old records is listed separately as historical reference; outliers are isolated and not counted in the trusted total. When input and output breakdowns are missing, the breakdown coverage is shown instead of estimates.

Caroline's appearance controls only the workbench and native windows. The built-in browser has no switch to force dark mode on web pages; page content is left to each site, which avoids inverted colors breaking images, documents, and natively dark pages.

## Subscriptions and API services

Native sign-in and API billing are separate. Exhausted quotas and failed requests never trigger an automatic switch.

1. On this computer, open **Settings → API services** and choose **Configure**. Enter your key and, for a custom gateway, its HTTPS endpoint. Click **Save** at the bottom right. After a successful save, the dialog closes and the list shows the connection status. Connections use the provider name or gateway domain, with numbers for duplicates. You can rename them later.
2. Adding a key fetches the model catalog without sending conversation content. To enable a subset, use **Choose models** to search and select first. A failed lookup does not save the connection. Retry or choose **Enter manually**. For an existing key, use **Manage models** and save to apply changes. Listed models do not guarantee inference access or quota.
3. **Advanced settings** controls protocol, engine access and remote access. Compatible engines are selected by default; remote access is off. Selecting Codex switches to the Responses API. Choosing another protocol deselects Codex. Claude Code supports Anthropic, DeepSeek and OpenRouter keys. The latter two use separate Messages routes without changing other engines. For other Anthropic Messages gateways that accept `x-api-key`, choose **Custom endpoint**, enter the base URL without `/v1/messages`, then select Claude Code to switch protocols. For an existing compatible key, use **Configure → Engine access** without re-entering the key. Freehand needs the local Pi SDK and Node, and keeps its own tools and approvals.
4. Choose a model labeled **API service** in the conversation menu. A provider may also appear under **Native settings**, which can use a different account or key. To use the current engine’s subscription, switch back to its native source. Changing engines disconnects the current service, after a confirmation if the conversation has history; to keep using the service in the new engine, choose its model there before sending a message.

Changing recipients or returning to the native engine with prior history requires local confirmation. The preview expires after two minutes or when history or the destination changes. Canceling preserves the current selection. Confirming sends no message. On the next request the managed service can receive earlier conversation text, not old tool records or attachments. Current instructions, new input and current tool results are part of model requests. Native engines can access full history again after switching back.

Remote access is off by default. Keys stay in a separate local user file, not in conversation records. Managed sessions do not use native accounts for background recaps, isolated questions or forking. After a pause, Caroline summarizes the recent conversation text over the same connection to write the work log and project memory; this counts toward that connection's usage. A child assistant created from a managed session keeps the parent's connection; if that connection is unavailable, creation stops until you choose a model again in the parent. Recheck changed or unavailable connections. Start a new conversation if history cannot fit. Do not repeat requests whose outcome is unknown.

### Check remaining subscription quota

With a subscription sign-in, open the model menu in a conversation. The Claude Code and Codex group headers show the quota left this week, with a green ring for the share remaining; Antigravity shows Gemini and Claude / GPT separately. Hover over a header to see the percentage used and the reset time. The OpenAI Codex group in Pi and Freehand shows it only when signed in to the same account as Codex. Reading quota uses no model allowance, and the number may be up to 5 minutes old. If nothing is shown, the current sign-in does not provide quota or it could not be read this time.

### Upgrading from older versions

Existing native sign-ins and conversations stay in place. At startup, Caroline imports recognizable official OpenAI and Anthropic API keys from its saved Codex and Claude Code settings into the local managed store. No verification request is sent. Original files, defaults and billing remain unchanged.

- Check **Settings → API services**. If no model ID is known, choose **Configure** and add model IDs to enable the paused connection.
- For a custom HTTPS gateway, choose the existing key source under **Custom gateway → Configure**. Enter the original endpoint, select the protocol and models, then confirm which engines can use the connection. You do not need to reenter the key.
- Subscription tokens, temporary startup credentials and private Pi or Freehand configurations are not imported. Check ambiguous or conflicting entries manually. Existing connections are never overwritten.
- Imports are one-time copies. Rotate managed keys separately. To roll back, first switch affected conversations to the native source and then remove the managed copy. Restarting does not recreate deleted imports.

## Enterprise access

Open **Settings → Enterprise access** on this computer and refresh the catalog. Choose a model under its provider name in the conversation menu. Existing sessions do not switch automatically. Pi and Freehand use native extensions. Claude Code and Codex use the local Pi SDK and Node with your existing enterprise sign-in and quota, without an extra API key.

Enterprise routes in Claude Code and Codex are local only. Confirm any transfer of existing conversation history. The native engine still handles tools and approvals; provider-hosted tools such as web search are not available. If access expires, the engine will not fall back to your subscription. Select the native source explicitly to switch back.

For services marked **Access checked on use**, the provider checks access when you use the model. **Refresh catalog** updates the model list but does not guarantee access. It does not send conversation content or copy credentials. Catalog access does not guarantee model permissions or remaining quota. If sign-in has expired, sign in locally before refreshing. Enterprise access does not create an API connection or automatically switch accounts.

## Interface language

Choose "简体中文 / English" in "Settings → Appearance and behavior" or in the header of the first-run setup page. The preference is stored in the current browser or device; switching does not reload the page and does not change user content, login state, or running tasks.

The interface language also sets the prompt language for sessions created afterwards. With English selected, new sessions use the English system prompt, skill instructions, and this English guide; existing sessions keep the language they were created with and do not change when you switch, and branches keep the language of their original session. Backend-created sessions (such as arrangements and Feishu Bots), as well as model-generated session titles, recaps, and project memory, follow the most recently reported interface language (project memory updates on its next rebuild).

Coverage currently includes the main navigation, the settings and first-run screens that have been connected, the operation terminal, usage, and similar pages. User content, and raw errors from engines or the backend that are not connected to translation, stay in their original language; not every screen is guaranteed to be translated.

## System notifications

On a Mac, when Caroline is in the background, you get a system notification when an assistant finishes, does not finish, or needs your confirmation. Click it to open that conversation. Turns you stop yourself do not notify. macOS asks for permission before the first notification.

Turn this off under Settings → Appearance and behavior → System notifications. If nothing appears, check System Settings → Notifications → Caroline. Notifications show the assistant name, or the conversation name for ordinary conversations, never the content. On macOS 13, nothing appears while the window is minimized or hidden. Nothing appears after you quit Caroline.

## Trying it on a phone over the local network

On Windows/Mac, in "Settings → Phone connection → Local network settings", tick "Enable trusted local network entry", choose this machine's private IPv4 address/prefix (for example `192.168.1.10/24`), save, and restart Caroline. If network adapter detection fails, you are told so explicitly and can fill it in by hand; the server verifies that the address really belongs to this machine and refuses public, loopback, or Tailscale 100.64/10 addresses. An access token is generated automatically the first time; the private configuration is stored in `~/.config/caroline/lan.json` and must not be published or committed to a repository.

Caroline listens on port 7865 on both the loopback address and the selected local network address, and accepts only this machine and the given subnet as sources. Native windows keep using the loopback entry; local network requests without the correct token are refused, except health probes. The settings page distinguishes saved configuration from actual listening state, and does not restart automatically or change the Windows firewall; if the phone cannot connect, check the trusted Wi-Fi, network isolation, and firewall rules.

On the computer itself, scan the QR code in "Settings → Phone connection", or click "Copy connection link" and open it in the phone's browser. The QR code is generated locally without an external QR service; the QR code and link are shown only on this machine's loopback entry, and the phone shows only the connection status. No connection QR code is generated when the entry is not open or listening failed. The first visit sets an HttpOnly cookie and then redirects to an address without the token. The connection page is open only on this machine's loopback entry; other devices cannot read the token. HTTP is not encrypted and is only suitable for temporary trials on a trusted local network; do not map the port to the public internet. An explicit `CAROLINE_REMOTE_BIND=all/0.0.0.0/any` also requires an access token; without one Caroline refuses to start rather than falling back to unauthenticated listening on all adapters.

To turn it off, untick it, save, and restart Caroline; saving a disabled setting does not immediately revoke a running listener. The listening subnet and access token are fixed when the backend starts, so saving configuration for other entry points does not suddenly change the token for a paired phone. When this machine's address changes within the same subnet (for example, after the router assigns a new address), Caroline switches to the new address within about 30 seconds and updates the QR code without a restart. After moving to a different subnet, the local network entry stays closed; the settings page explains why and offers a button to use a current address of this machine, which takes effect after saving and restarting. The local entry keeps working throughout. Phone layout, model calls, and recovery after disconnection need to be accepted on a real device.

The old `CAROLINE_REMOTE_BIND=lan:<private IPv4>/<prefix>` environment variable still works and takes precedence, and the settings page shows it read-only. The old access token still comes from `CAROLINE_REMOTE_TOKEN` in `~/.config/caroline/env`; do not publish it. To turn off the old method, change it to `loopback` and restart.

## Phone connection through Tailscale (HTTPS)

Both the Windows/Mac computer and the phone need Tailscale installed and signed in to the same account. Caroline does not install Tailscale or change its Serve configuration automatically.

1. On the computer, open "Settings → Phone connection", tick "Enable dedicated Tailscale entry", keep the default local forwarding port `7866`, and save. The port must be 1024-65535 and must differ from Caroline's local port.
2. Restart Caroline through the normal restart procedure. Saving by itself does not restart or start a new listener; the interface distinguishes saved configuration from actual listening state. A private access token is generated automatically the first time and stored in `~/.config/caroline/tailscale.json` in your user directory; it is not shown in the settings save response. The dedicated entry listens only on `127.0.0.1`, and generating a token does not open the local network.
3. Run `tailscale serve --bg http://127.0.0.1:7866` in a local terminal. On Windows the settings page provides a PowerShell command with the full CLI path, for cases where it is installed but PATH has not taken effect. If the domain or port already has another Serve service, check the configuration first rather than overwriting it.
4. Click "Refresh status" and scan the "Tailscale connection (HTTPS)" QR code. Not installed, not signed in, Serve not pointing at Caroline, and failure to read status are all reported explicitly; a read failure is never disguised as "not configured".

An existing `CAROLINE_SERVE_PORT` environment variable or `~/.config/caroline/env` configuration keeps working; the settings page marks it as externally managed and does not overwrite the old value. When the main entry is explicitly configured to listen on all adapters, change it to `loopback` by hand before using this panel.

Requests forwarded through Serve appear to Caroline to come from this machine, so this entry does not trust local origin: business requests must carry the access token, with public read exceptions only for the identity probe and the home screen icon; without a configured token the entry refuses to start. After the first scan, an HttpOnly cookie with the `Secure` flag is set, and afterwards you can open the address directly; in the phone's browser you can add it to the home screen. The local-machine checks reserved for deployment scripts and the connection page credentials are not open on this entry either.

The settings page generates a connection link only when the matching port has an HTTPS listener forwarding to Caroline; with no listener or with HTTP it shows "not configured yet". If the QR code component fails to load, an explicit error is shown; copying the link does not depend on the QR code loading.

Use only `tailscale serve`, never `tailscale funnel`: the latter exposes Caroline to the internet. When Funnel is detected in the configuration, Caroline refuses to generate a pairing link and asks you to close the public entry first; this does not replace Tailscale's own access control and network acceptance. The phone cannot connect while the computer is asleep.

To turn it off, untick it, save, and restart Caroline; saving a disabled setting does not immediately revoke a running entry or token, and with the old environment variable method you must remove `CAROLINE_SERVE_PORT` and restart. Caroline never runs a global `tailscale serve reset`, to avoid clearing other services. The QR code, copied link, and actual phone access still need to be accepted on the target device.

## Updates and when changes take effect

The macOS release checks for a new version about every 30 minutes, then downloads and verifies it in the background (about 48 MB); when it is ready, "Restart to update" appears at the bottom of the sidebar. Caroline never installs or restarts on its own. You can also check, download, and install manually on the settings page. After you confirm an in-app update on macOS, the new version is prepared first, then the native host stops the current backend and switches the payload and desktop app; if the new version fails its startup check, the old version is restored automatically. If uninterruptible external write operations are found during preparation, the update does not start.

Windows does not support in-app updates yet; quit the app and run the new installer, see [First-run setup](first-run.md#windows). That installation flow does not have the full update and startup-failure rollback guarantees held by the macOS host described above.

A source development environment shows "Development · source sync" and does not download or install release packages. The setting's hint shows both the payload and host versions; if they differ, the code and the desktop shell have not taken effect together and need the development sync procedure.

Refreshing front-end resources and restarting the backend process are different operations. Whether a change needs a restart depends on which layer it is in; code having been synced does not mean the running Python or native shell has loaded the new version.

An ordinary restart replaces only the backend, supervised by the native Supervisor on macOS/Windows or by systemd on Linux, without waiting for all sessions to finish. History is restored from persistent records, unconfirmed tools are not rerun automatically, and external write operations still in progress may block the restart.

Restarting interrupts terminals and Agents in the process. In a shared environment, take stock of the shared tree first, then sync and restart only after explicit authorization. Product releases, runtime code sync, and user data sync are handled separately and do not substitute for one another.

Fault reports should give both the installed version and the time of the fault; see [Logs and fault reports](diagnostics.md).

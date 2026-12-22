# Caroline

Caroline is a desktop AI workbench that lets you switch between multiple coding engines.

When you use several AI coding engines at the same time — say Claude Code, Codex, Pi Agent, Antigravity, or Freehand — each one maintains its own sessions and context. Solutions discussed, decisions made, and project knowledge built up in one engine are invisible to the others. Switching engines means starting over.

Caroline sits above these engines and maintains a unified project memory and session history, so different engines can work within the same context. In a Shepherd session you can switch engines mid-conversation, and project memory is shared across sessions. When an engine is no longer the right fit, moving to another one does not require rebuilding context.

## Key Features

- **Multi-engine switching** — switch between Claude Code, Codex, Pi Agent, Antigravity, and Freehand within the same Shepherd session without losing context; whether images and attachments carry over depends on the target engine.
- **Unified memory** — project knowledge, decisions, and progress persist across engines; a new engine picks up where the last one left off.
- **Session management** — session history is archived in one place, with compression, checkpoints, and cross-session search.
- **Assistants and tasks** — organize work into assistants, track task status, and reference code repositories.
- **Built-in apps** — ships with 8 desktop apps: Memo, Excalidraw, Reader, Terminal, Browser, Monaco IDE, File Browser, and TaskNote.
- **Free web search and fetch** — Pi Agent gets built-in `web_search` and `web_fetch` with no API key. Search runs on DuckDuckGo in a throwaway anonymous tab of the desktop shell's built-in browser; fetch reads pages over direct HTTP with public-address and per-redirect checks. Neither carries your cookies or sign-in. Claude and Codex keep their own native web tools.
- **Scheduled tasks** — set up timed or manually triggered maintenance and execution tasks.
- **One-shot agent runs** — from a Shepherd session, hand a standalone task to a different model with `caroline-agent` and get the final reply back in the same turn. Tasks currently run on Freehand only, and conversations using an API service connection cannot start them.
- **API services** — connect model providers with your own API keys, next to each engine's native sign-in. The two are billed separately and never switch automatically.
- **Mobile access** — connect from a phone over a trusted local network or your own Tailscale network by scanning a QR code.

## Status

Early preview, designed for personal use on a single machine. macOS uses a Swift native shell; Windows has a Rust / WebView2 native shell — see [Windows notes](docs/windows.md); Linux can run as a headless service. Caroline does not ship any engine CLI; you need to install and sign in to each engine yourself.

## Quick Start

Source-based setup on macOS / Linux. Requires Python ≥ 3.11, Node ≥ 22.19, npm, and Git.

```bash
git clone https://github.com/roger36x/caroline.git && cd caroline
bash caroline/bin/caroline prepare            # set up the managed runtimes and the Claude SDK for Shepherd
bash caroline/bin/caroline deps               # check dependencies
bash scripts/dev/build-builtin-apps.sh        # build built-in apps (requires npm)
bash caroline/bin/caroline ui 7865            # open http://127.0.0.1:7865/ for first-run setup
```

`prepare` and the app build download dependencies; `ui` itself downloads nothing. If you skip `prepare`, Claude is not available in Shepherd sessions. For packaged installation and Windows entry points, see [First-run setup](caroline-docs/en/first-run.md).

## Documentation

- [User manual](caroline-docs/en/00-index.md)
- [Feature inventory](docs/feature-inventory.md) (Chinese)
- [Development & maintenance](docs/00-index.md) (Chinese)

## Repository Structure

| Directory | Contents |
| --- | --- |
| caroline/ | Python server, engine adapters, and tests |
| desktop/ | macOS Swift shell and other native shells |
| frontend/ | Workbench UI and built-in apps |
| caroline-docs/ | User manual (shipped with the product) |
| docs/ | Development notes (not shipped) |

## Configuration

Network and organization-specific addresses are not hard-coded. Set them as environment variables; those marked “Yes” can also go in `~/.config/caroline/env`. Restart Caroline after a change.

| Variable | Purpose | `env` file |
| --- | --- | --- |
| `CAROLINE_INTERNAL_DOMAINS` | Comma-separated internal domains; Pi's web tools will not fetch these | Yes |
| `CAROLINE_WEB_TOOLS` | Set to `0` to disable Pi's `web_search` and `web_fetch` (on by default) | Yes |
| `CAROLINE_REMOTE_TOKEN` | Older way to allow remote access with a token | Yes |
| `CAROLINE_UPDATE_BASE` | Self-hosted update URL; unset means no update checks | No |
| `CAROLINE_SETUP_PROXY` | Proxy for runtime downloads if direct access fails | No |

On macOS and Windows, set up phone access in **Settings → Phone connection** rather than with `CAROLINE_REMOTE_TOKEN`: by default, that variable alone makes Caroline listen on all network interfaces over unencrypted HTTP. See [Settings](caroline-docs/en/settings.md).

## Development

Start by reading [AGENTS.md](AGENTS.md). Dependency check and tests:

```bash
bash caroline/bin/caroline deps
bash scripts/dev/refactor-gate.sh quick
bash scripts/dev/refactor-gate.sh full
```

Tests are organized into `quick / module / full / release` tiers. See the [development guide](docs/development.md) for details. Sync and restart procedures are in the [release notes](docs/release.md).

## License

Copyright 2026 roger36x

Apache-2.0 — see [LICENSE](LICENSE). Third-party components and their licenses are listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). Contributions welcome — see [CONTRIBUTING.md](CONTRIBUTING.md).

---

# Caroline

Caroline 是一个可多引擎切换的桌面 AI 工作台。

当你同时使用多种 AI 编程引擎——比如 Claude Code、Codex、Pi Agent、Antigravity、Freehand——它们各自维护独立的会话和上下文，彼此之间的工作记忆是隔离的。在一个引擎里讨论过的方案、做过的决定、建立的项目认知，换到另一个引擎就需要从头说起。

Caroline 解决的是这个问题。它在多个引擎之上维护统一的项目记忆和会话历史，使得不同引擎可以在同一个工作上下文中协作。你可以在同一个 Shepherd 会话中切换引擎，项目记忆也在不同会话之间共享。当某个引擎不再适合当前任务时，切换到另一个引擎不需要重建上下文。

## 主要能力

- **多引擎切换**：在同一个 Shepherd 会话中切换 Claude Code、Codex、Pi Agent、Antigravity 和 Freehand，工作上下文不中断；图片和附件能否迁移取决于目标引擎。
- **统一记忆**：项目认知、决策记录和工作进展跨引擎持久保存，新引擎接手时自动获取已有认知。
- **会话管理**：会话历史统一归档，支持压缩、检查点和跨会话检索。
- **助理与任务**：按项目组织助理，管理任务状态和代码仓引用。
- **内置工具**：随附 8 个桌面应用——备忘录、Excalidraw、阅读器、终端、浏览器、Monaco IDE、文件浏览器和 TaskNote。
- **免费网页搜索与抓取**：Pi Agent 内置 `web_search` 和 `web_fetch`，无需 API key。搜索在桌面壳内置浏览器的一次性匿名标签中使用 DuckDuckGo；抓取以直连 HTTP 读取网页，并逐跳校验公网地址和重定向。两者都不携带用户 Cookie 或登录身份。Claude 和 Codex 继续使用各自原生的网页工具。
- **定时安排**：设置定时或手动触发的维护与执行任务。
- **跨引擎子代理**：在 Shepherd 会话中用 `caroline-agent` 把一段独立任务交给另一个模型，并在同一回合取回最终回复。目前任务只能由 Freehand 执行，使用 API 服务连接的会话不能派发。
- **API 服务**：用自己的 API key 接入模型服务商，与各引擎的原生登录并存；两者分开计费，不会自动互换。
- **手机访问**：通过可信局域网或自己的 Tailscale 网络，用手机扫码连入工作台。

## 状态

早期预览版，面向个人在本机使用。macOS 使用 Swift 原生壳；Windows 有 Rust／WebView2 原生壳，详见 [Windows 说明](docs/windows.md)；Linux 可作为无界面服务运行。Caroline 不分发任何引擎 CLI，需要用户自行安装和登录。

## 快速开始

macOS／Linux 源码启动，需要 Python ≥ 3.11、Node ≥ 22.19、npm 和 Git。

```bash
git clone https://github.com/roger36x/caroline.git && cd caroline
bash caroline/bin/caroline prepare            # 准备托管运行时和 Shepherd 所需的 Claude SDK
bash caroline/bin/caroline deps               # 检查依赖
bash scripts/dev/build-builtin-apps.sh        # 构建内置应用（需要 npm）
bash caroline/bin/caroline ui 7865            # 打开 http://127.0.0.1:7865/ 进入首次设置
```

`prepare` 和内置应用构建需要联网下载依赖，`ui` 启动本身不下载。跳过 `prepare` 时，Shepherd 会话中无法使用 Claude。发行安装与 Windows 入口见[首次设置](caroline-docs/first-run.md)。

## 文档

- [使用手册](caroline-docs/00-index.md)
- [核心功能盘点](docs/feature-inventory.md)
- [开发与维护](docs/00-index.md)

## 仓库结构

| 目录 | 内容 |
| --- | --- |
| caroline/ | Python 服务、引擎适配与测试 |
| desktop/ | macOS Swift 壳及其他原生壳 |
| frontend/ | 工作台界面和内置应用 |
| caroline-docs/ | 使用手册（随产品分发） |
| docs/ | 开发说明（不随产品分发） |

## 配置

组织或网络相关的地址不写进代码，通过环境变量提供；标“可以”的也能写进 `~/.config/caroline/env`。修改后重启 Caroline 生效。

| 变量 | 用途 | 写进 `env` 文件 |
| --- | --- | --- |
| `CAROLINE_INTERNAL_DOMAINS` | 逗号分隔的内网域名，Pi 的网页工具不抓取这些域名 | 可以 |
| `CAROLINE_WEB_TOOLS` | 设为 `0` 可关闭 Pi 的 `web_search` 和 `web_fetch`（默认开启） | 可以 |
| `CAROLINE_REMOTE_TOKEN` | 旧的远程访问方式，访问时须带该令牌 | 可以 |
| `CAROLINE_UPDATE_BASE` | 自托管的更新地址；不设置则不检查更新 | 不可以 |
| `CAROLINE_SETUP_PROXY` | 直连下载运行时失败时使用的代理 | 不可以 |

macOS 和 Windows 上的手机访问请在「设置 → 手机连接」中配置，不建议使用 `CAROLINE_REMOTE_TOKEN`：默认情况下，单独设置该变量会让 Caroline 以未加密的 HTTP 监听所有网卡。详见[设置](caroline-docs/settings.md)。

## 开发

开工先读 [AGENTS.md](AGENTS.md)。依赖检查与测试：

```bash
bash caroline/bin/caroline deps
bash scripts/dev/refactor-gate.sh quick
bash scripts/dev/refactor-gate.sh full
```

测试分 `quick / module / full / release` 四层，详见[开发指南](docs/development.md)。同步和重启流程见[交付说明](docs/release.md)。

## 许可

Copyright 2026 roger36x

Apache-2.0，见 [LICENSE](LICENSE)。第三方组件及其许可见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。欢迎贡献，方式见 [CONTRIBUTING.md](CONTRIBUTING.md)。

---
name: pi-agent-setup
description: 配置和排查 Caroline 的 Pi，包括环境检查、安装、模型服务登录、请求验证、故障诊断和反馈草稿。
---

# Pi 配置与排查

检查和安装操作交给脚本执行，你只负责解释结果和决定下一步。即使 Pi 尚未安装或无法运行，检查和诊断命令也应正常工作。

作为 Caroline 临时配置会话运行时，先阅读 [references/runtime-agent.md](references/runtime-agent.md)（其中定义了完成标准、状态流转和输出格式）；普通命令行排查不需要读该文件。

## 步骤

1. 先运行只读检查：

   ```bash
   python3 .claude/skills/pi-agent-setup/scripts/pi_setup.py check --json
   ```

2. 根据返回的 `next_actions` 说明当前状态。只处理未通过项，不要覆盖已有的 Pi 配置或有效登录态。
3. 安装或修复前，向用户展示对应动作的 `label`、`command` 和 `effect`，等用户明确要求后再执行。
4. 遇到密码、单点登录、浏览器授权或设备确认时，使用 Caroline 交互终端并暂停；用户完成后重新运行 `check`。
5. 只有向指定模型服务跑通一次真实最小请求，才算配置完成。二进制存在、配置文件存在或服务状态正常都不能替代真实请求验证。

## 子命令

- `check`：检查 Node、npm、Pi 和本地模型目录，不改动环境。
- `plan`：输出建议的下一步动作，不执行任何命令。
- `diagnose`：生成去掉敏感信息的可分享诊断，不得补充会话正文、用户文件、完整配置或凭证。
- `report-draft`：根据诊断生成问题反馈草稿，未经用户确认不得外发。

## 模型服务登录与校验

- 打开 `pi` 交互终端，引导用户输入 `/login` 选择对应服务，不要读取或代填 API key。
- `pi auth check` 必须指定具体服务名，且不能带 `--credentials`；它的结果只证明该服务的凭证状态。

## 诊断与反馈

生成诊断：

```bash
python3 .claude/skills/pi-agent-setup/scripts/pi_setup.py diagnose --json
```

生成反馈草稿：

```bash
python3 .claude/skills/pi-agent-setup/scripts/pi_setup.py report-draft \
  --error-code PI-UNKNOWN --summary "用户可见的故障现象"
```

诊断和草稿只保存在本机。是否提交以及提交到哪里由用户决定；提交前先检查是否已有重复问题，并取得用户同意。

## 停止条件

- 状态为 `needs_user`：等待用户完成交互，不要自动重试。
- 状态为 `uncertain`：保留操作编号和证据，不要重复安装或新建资源。
- 检测到疑似凭证：立即停止外发，只保留本机去敏后的结果。

# Caroline 工作规则

## 数据与安全

- 不限制模型来源，但不得把个人数据或其他受合规约束的数据发给无权接收的外部模型或服务。任务不需要单个用户数据时，只查询不含身份信息的结果或汇总数据；做不到就拒绝执行。
- 合规敏感内容，以及对组织或具名个人的评价，不得写入本仓库；Git 历史视为其他协作者可见。
- API key、token 及其他凭证不得写入仓库、日志、命令参数或发行包。配置里只放占位符，凭证保存在受控的本机目录。

## 共享改动与重启

- 重启后端会中断正在运行的回合，未得到用户明确同意不得重启。结果尚未确认的外部操作，不得重复执行。
- 执行 `sync-home`、提交共享改动或重启前，必须盘点共享工作树的全部改动、暂存区和相关会话，不得覆盖或夹带他人的未完成改动。
- 用户同意重启后，先读 `/caroline-probe`。若 `supervised` 不是 `true`，从 Caroline 外安装新版原生壳并重新打开，确认 `supervised` 为 `true` 后再继续；不得让旧版本自行升级。
- 若 `supervised` 为 `true`，在源码仓根目录执行 `bash caroline/bin/caroline sync-home`，再执行 `"$HOME/.local/share/caroline/home/caroline/bin/caroline-restart" --detach --yes --note "回来后要做的事"`。恢复后 Caroline 会自动通知你和其他被中断的会话继续，不要再逐个留言唤醒；返回的 `resume.ok` 不是 `true` 时才手工处理。重启交由原生壳完成，不得改用 launchd、nohup、进程扫描或手工信号。

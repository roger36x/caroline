# App Control 契约

App Control Runtime 统一管理应用发现、观察、动作、租约、授权和回执。CLI、MCP 与浏览器桥是接入通道，不能分别实现一套绕过 Runtime 的权限判断。

## 应用声明

新建或更新应用必须声明 `agent_operability: none|L1|L2|L3|L4`。none 需给出 `agent_operability_reason`；其他等级须有匹配的 `agent_control`。等级说明能力范围，不证明某个 adapter 已实现全部能力。

| 等级 | 能力 |
| --- | --- |
| L1 | 打开与观察 |
| L2 | 增加可撤回的本地修改 |
| L3 | 增加需授权的外部写入 |
| L4 | 增加后台执行、事件等待与恢复 |

结构以 [app-definition schema](../../schemas/app-definition.schema.json) 和 [agent-control schema](../../schemas/agent-control.schema.json)为准。控制声明包含 identity、资源、observations、actions、permissions、events、receipts；不要从历史示例推断默认权限。

## 身份与执行

[capability.py](../../caroline/lib/app_control/capability.py)使用会话随机能力令牌和进程身份校验。公开 session id 不构成授权；Unix Socket 请求还核对进程归属。令牌不得进入源码、日志正文或永久会话历史。

[Runtime](../../caroline/lib/app_control/runtime.py)持久化租约、操作、审批与回执。动作检查资源范围、当前状态、预期观察版本及幂等条件。导航后旧节点或观察可能失效，调用方应重新观察，不能盲目重放点击。

Agent 自开页面与接管用户页面分别处理；设置和授权界面受保护。浏览器原生桥负责观测和动作，后台执行与等待由对应 operation 状态恢复，不能拿前台 DOM 租约冒充长期授权。

## 连续执行

[plan_run.py](../../caroline/lib/app_control/plan_run.py) 把 2–8 步作为一条 `plan` 操作提交，用户确认一次后状态为 `executing`，自身不派发；每一步另建普通操作，沿用原有派发、超时、暂停和回执规则，`plan_id` 指回整组。由整组确认覆盖的步骤记为 `approved:plan`。

- 执行每步前重新读取页面，按角色与名称匹配唯一元素，并绑定当时的节点和版本。被覆盖的步骤不做整页比对，核对与点击之间仍有短暂间隔；单独确认的步骤保留整页比对。
- [plan.py](../../caroline/lib/app_control/plan.py) 判断哪些步骤须单独确认。按钮只放行一份明确的名称，其余一律再问。页面名称由网站提供，不能证明真实作用。
- 任何一步未成功即停止，不重做、不改选目标。运行时重启后整组记为失败且结果未知，不续跑。

## 浏览器文档读取

`open` 成功只表示标签已创建。`inspect document` 在主文档提交后读取；默认等待 3 秒，`settle_ms=0` 只跳过稳定性等待，不跳过导航检查。`settled=true` 仅表示文档加载完成，且同一导航代次的地址、文档身份和节点数连续两次相符，不能证明业务结果已更新。真实页面可以没有可操作节点。已提交页面在等待预算耗尽时可返回 `settled=false`。

- `navigation_pending`：初始空白、尚未提交或采样时发生切换。只在原期限内对原标签有限重读，不重开、不重放动作。
- `navigation_failed`：宿主已报告加载失败，停止并核对原因。这两类回执均不提供节点；旧页面未发送的控件操作和审批失效，已发送动作仍保留回执及只读条件探测。只有新的有效文档观察才能解除 `navigation_reinspect_required`。
- `app-control trace <operation_id>` 的 `timing` 中，`queued_ms` 表示创建到领取，`run_ms` 表示领取到收到回执。支持分段计时的宿主另给出 `settle_ms`（实际等待，非预算）、`adapter_ms`（读取）和 `return_ms`（宿主准备回传到运行时收到的估计时间）。后三项属于执行期间，不能再与 `run_ms` 相加；旧宿主或时钟异常时缺项不作零处理。

## 验证

至少检查未授权、资源越界、页面更新、重复请求、人工接管、断线恢复和敏感证据处理。截图与正文仍需按实际内容判断，不能因结构化字段已脱敏就保证整份材料可公开。

开发验证入口在源码仓的 `docs/agent-operable-app.md`。

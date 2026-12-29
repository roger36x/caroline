---
name: app-control
description: 操作 Caroline 内置浏览器，包括打开和读取网页、填写、点击、按键与截图。默认使用不带用户身份的独立页面；确需登录时先按说明取得用户同意。
---

# App Control

通过 `app-control` 命令行操作内置浏览器与受控窗口，租约、权限、幂等和回执均由 Caroline 运行时强制执行。不要直接调用 `/host/*` 接口、注入任意 JavaScript 或尝试获取宿主令牌。

## 打开或接管页面

- **新建独立页面（默认）：** 执行 `app-control open <url>` 打开并持有隔离标签，不需要用户点击确认。该标签使用独立存储，不含用户的 Cookie 和内网单点登录，适合公开查资料、读文档和填写公开表单。
- **使用登录态打开：** 仅当任务确需内网或登录态时执行 `app-control open <url> --with-identity`。首次访问由 Caroline 弹窗请求用户同意，批准后该站点记住一天，后续标签不再逐次确认；已授权站点清单不向模型暴露，用户可在设置页查看和撤销。未获授权时不要反复重试，也不要切回隔离标签绕过登录墙。
- **接管用户已开页面：** 用户希望你在他已打开的页面上操作时，先由用户点击「交给 Agent」，再执行 `app-control claim`。这一步限制的是以用户身份操作页面，必须由用户主动发起。

## 基本流程

1. **探测运行状态与标签：** 先用轻量的 `app-control probe` 确认运行时与宿主就绪及扩展能力（如 `host.observe_after`），用 `app-control tabs` 查看当前会话持有的标签；仅在需要核对完整应用清单与动作参数声明时再执行 `app-control list`。
2. **获取页面租约：** 自行开页用 `app-control open`；接管用户页面时等用户点「交给 Agent」后再执行 `app-control claim`。若提示没有委托，停下来请用户点击按钮。
3. **读取页面结构：** 用 `app-control inspect document` 获取结构化节点树。该命令在主文档提交后才读取，并默认等待最多 3 秒使文档稳定（`settle_ms` 默认 `3000`；传 `settle_ms: 0` 仅跳过稳定性等待，不跳过导航检查）；返回 `settled: true` 表示页面加载完成且同一导航代次的地址、文档身份与节点数连续两次一致（预算耗尽时已提交页面可返回 `settled: false`），因此刚打开或跳转后不必盲目轮询或无故调大 `max_nodes`。返回节点包含 `role`、`name`、`states`、`state_sources`、`selected_values`、`frame_id` 以及弹窗/菜单栈，顶层 `text` 保留原始换行可直接阅读。`canvas`、`svg`、`video`、`audio`、`iframe` 也会进入节点树并带位置尺寸，遇到这些无法读取正文的区域应改用截图。页面较大时可用 `--input '{"find":"关键字"}'` 仅取命中项及祖先，用 `root_node_id` 限定子树，或用 `include_offscreen` 读取视口外内容；返回 `truncated: true` 说明被 `max_nodes` 截断，可调大 `max_nodes` 或缩小查询范围。后续动作须携带本次返回的 `observation_version`，页面跳转或重绘导致版本过期时先重新观察。
4. **执行交互动作：** 填写、选择、输入、悬停、滚动以及 `dblclick`、`check`、`uncheck`、`focus`、`blur` 统一通过 `app-control act <动作> --input '<JSON>' --expected-version <版本>` 执行；拖拽用 `drag`，传入 `source` 和 `target`。目标支持 `node_id`（仅本次观察有效）、`selector` 或更稳定的 `locator`（支持 `role`、`name`、`text`、`test_id`、`selector`、`exact`、`nth`，其中 `nth` 从 `0` 起，`-1` 表示最后一个）。动作会自动等待元素出现、可见、可用且稳定；指针动作会在元素内部寻找未遮挡点，失败时返回遮挡节点与候选点，绝不穿透点击。`fill` 只改值不提交；`click`、`hover`、`dblclick`、`check`、`uncheck`、`drag`、`type`、`press` 均由宿主发送真实鼠标或按键事件。
5. **外部写入确认与幂等：** `click`、`dblclick`、`check`、`uncheck`、`drag`、`press`、`coordinate_click` 等可能产生外部写入的动作，必须携带唯一的 `--idempotency-key`，并用 `--intent "一句话说明业务目的"` 告诉用户正在审批什么。`--intent` 写业务目的，不要复述“点击元素”这类技术动作；它只供说明，不改变权限等级。运行时等用户确认后再执行。仅在结构化节点无法定位目标时才用 `coordinate_click`，并须带上最新 `inspect` 版本；不要用其他动作模拟提交。
   单步点击会核对整页：从提交到用户点允许之间，页面有任何变化都返回 `approval_target_changed`，动作没有执行；重新 `inspect` 后再提交，不要反复重试同一次点击。确认默认等 3 分钟；用户在该页点击、滚动或输入会取消待确认的动作。
6. **多步操作一次提交（优先使用）：** 已经知道接下来的几步时用 `app-control run`，不要逐个 `act`，见下节。
7. **导航与标签管理：** 导航使用 `navigate`、`back`、`forward`、`reload`；`activate` 用于确认后台执行目标，不会抢占用户前台；需要用户接着处理原表单时用 `handoff`（经确认后展示并移交当前绑定的原标签，不要重开 URL）；`close` 关掉标签（需确认）。
8. **核对回执与排障：** 回执中 `requires_reinspect` 为真时，先重新 `inspect` 再继续。用 `app-control receipt <operation_id>` 取最终回执；失败或慢操作时用 `app-control trace <operation_id>` 查看等待次数、目标矩形、遮挡命中、页面归属、事件时间线及 `timing` 分段耗时（`queued_ms` 为排队领取耗时，`run_ms` 为执行总耗时；支持分段计时的宿主另返回其内部的 `settle_ms` 实际稳定等待、`adapter_ms` 读取执行和 `return_ms` 回传耗时，后三项已包含在 `run_ms` 内，不要重复相加；`trace` 会隐藏输入的文字和表单值）。
9. **归还控制权：** 任务结束后执行 `app-control yield`。

## 多步连续执行

`app-control run` 一次提交 2–8 步，用户只确认一次，运行时逐步“读页核对 → 执行 → 等结果”，最后只返回结果和页面变化：

```
app-control run - --expected-version <版本> --idempotency-key <唯一键> --intent "把实例名称改为 demo" <<'EOF'
[{"action":"click","target":{"role":"button","name":"编辑"},"expect":{"locator":{"role":"dialog"},"state":"visible"}},
 {"action":"fill","target":{"role":"textbox","name":"名称"},"value":"demo"},
 {"action":"click","target":{"role":"button","name":"下一步"},"expect":{"text":"确认信息"}}]
EOF
```

- **动作：** `click`、`check`、`uncheck`、`hover`、`fill`、`select`、`type`、`press`。打开、跳转、关闭、拖拽和坐标点击仍单独执行。
- **目标：** 必须写 `role` 和 `name`，与 `inspect` 返回的完全一致；当前页面有同名元素时再加 `node_id`。前面步骤打开后才出现的元素可以直接写名称。
- **预期：** `click` 和 `press` 必须写 `expect`（字段同 `wait_for`），选操作之后才会出现的内容；操作前就在页面上的文字证明不了什么。
- **单独确认：** 提交、删除、发布、付款、按 Enter，以及名称或类型看不出作用的步骤，执行到时会再问用户一次。能不放进来的提交动作，留到最后一步。
- **成功：** `changes` 给出新出现的元素（含 `node_id`）和文字，`observation_version` 可直接用于下一次操作，不必再读整页；`truncated:true` 时才需要重新 `inspect`。
- **停下：** `stopped_at` 是停在第几步，`steps` 列出每步状态。`done` 的不要重做；`executed_unverified` 是已执行但没等到预期结果，`unknown` 是无法确认是否执行，两者都先核对页面。重新 `inspect` 后，只为剩余步骤提交新的一组。`target_not_found`、`target_ambiguous` 表示名称对不上或不唯一，`origin_changed` 表示已到别的站点。
- 执行期间同一页面不接受其他动作（`plan_in_progress`）；Caroline 重启后不续跑。

## 后台执行与截图

- **后台执行：** 自行打开的页面默认在后台运行，动作按租约的 `resource_id` 定向投递，无需切换用户当前标签或置前 Caroline。后台兼容性取决于具体网站；依赖前台可见性或系统弹窗的流程若在后台受阻，直接报告并交由用户处理，不要抢占前台或绕过审批。
- **截图：** 执行 `app-control inspect screenshot`（`--input '{"full_page":true}'` 截整页，`--input '{"clip":{"x":0,"y":0,"width":800,"height":600}}'` 截局部）。自开的隔离标签截图与读文本同级，无需逐次确认；带身份的标签和用户委托的页面仍须逐次确认。所有截图都会自动遮挡密码和令牌类输入框。需要把截图展示给用户时，在回复中写 `![说明](/workbench/view?raw=1&path=<回执 path，需 URL 编码>)`，聊天区会直接内嵌显示（只认该本机接口，外链会退化为链接文本）。结构化观察仍为默认方式。

## 网络排障与等待条件

- **筛选摘要（实验）**：仅在 `app-control probe` 或 MCP `browser_status` 返回 `host.observe_after=filter_summary_v1` 时使用。单选 `select` 须指定租约、最新文档版本、幂等键和 `node_id`，`input.wait_for` 指向原先不可见的唯一结果区，例如 `{"selector":"#results","state":"visible"}`。在 `input` 外加 `--observe-after '{"scope":"#results"}'`（MCP 为 `observe_after`）。摘要仅列按钮名和禁用状态，不证明业务成功。缺失、过期、对象变更或需继续操作时先 `inspect document` 核实，不能重放。

- **导航未完成：** `open` 只确认建好了标签。`navigation_pending` 时在原期限内有限次重读同一标签的 `inspect document`；`navigation_failed` 时停止并排查。`navigation_reinspect_required` 要求先重新读取文档、核对目标，不能重放旧动作。`settled=true` 不证明业务数据已经更新。

- **资源加载排障：** 执行 `app-control inspect network --input '{"limit":200}'`，返回同源页面的资源时序、类型、传输大小与协议；地址仅保留 `origin + path`，不含查询串、请求头或响应正文。
- **选择与常规等待：** 多选框用 `select --input '{"selector":"#team","values":["A","B"]}'`，单选仍用 `value`。`wait` 支持等待 `text`、`selector`、`locator`、`url`（`url_mode` 可选 `equals`/`contains`/`prefix`）或 `network_idle`，配 `timeout_ms`；配合 `selector`/`locator` 时还可指定 `attached`、`detached`、`visible`、`hidden`、`enabled`、`disabled`、`checked`、`unchecked`、`mixed` 状态及 `value`/`values`。`network_idle` 同时等待 DOM 稳定与同源 Fetch/XHR 清零，不统计跨域 iframe、WebSocket、图片和字体请求。
- **写入结果未知：** 断线、运行端重启或超时后，先用原操作号查 `receipt`。`execution_uncertain:true` 或 `next_step:verify_outcome_do_not_replay` 表示无法确认结果，即使状态为 `failed` 也不能断定未执行。只读核对页面和业务记录；不要重放、换幂等键、刷新或关闭现场。重新观察只恢复页面操作资格，不证明写入未发生。无法核实时停下并告知用户。
- **动作后置条件（`wait_for`）：** 发布、多层确认等异步操作可在动作 `input` 中加入 `wait_for`（字段同 `wait`），例如 `{"selector":"#publish","wait_for":{"selector":"[role=dialog]","state":"visible","timeout_ms":10000}}`。系统会先审批并执行动作，再只读探测条件；`action_executed:true` 不等于 `condition_met:true`。未带后置条件的指针回执会标为 `outcome:delivery_only`、`effect_verified:false`，不得据此宣称业务完成。发生 `postcondition_timeout` 时查询回执并重新观察，不得换幂等键重复点击。
- **长等待：** 执行 `app-control act wait --timeout 0 --input '<条件>'` 立即拿到 `operation_id`，再用 `app-control status <operation_id>` 短查询。`timeout_ms` 上限为 `1800000`（30 分钟），运行时约每秒探测一次；重启会保留原期限且只恢复只读探测，绝不重放写动作。常用字段：`state:enabled` 等按钮解锁，`abort_if` 指定失败提示选择器（出现时返回 `wait_aborted`），`guard_url` 绑定完整业务页 URL 含查询串与 hash（变化时返回 `resource_changed`；仅在明确预期跳转时才省略）。标签关闭、用户介入或租约失效都会结束等待。

## 需要人工处理的情况

- **系统弹窗与跨域内容：** 遇到 `alert`/`confirm`/`prompt`、文件选择框或下载保存框时，宿主会暂停租约并在回执中标为 `needs_user`。用户处理完交还租约后，旧排队动作不会续跑；你必须先重新执行 `inspect document` 核对 URL、工单或发布对象再继续（`human_intervention_reinspect_required` 表示尚未复核）。快照中的 `capabilities` 与 `opaque_frames` 会标明无法读取的跨域 iframe，遇到后直接停下来告知用户，不要绕行。
- **用户介入与状态失效：** 用户在页面上点击、输入、导航或收回控制后，租约会暂停或失效（自开页仅被查看后切走仍可后台运行，但已有真人介入的暂停页需等用户切回）。遇到 `lease_revoked`、`stale_or_missing_node`、`locator_ambiguous`、目标等待超时或版本冲突时立即停止当前动作，不要自动绕过或重复提交。可操作性失败会明确返回不可见、禁用、不稳定或被遮挡。租约报 `browser_tab_unavailable` 时说明标签已不在，重新 `open` 或请用户重新委托。
- **敏感字段：** 返回 `sensitive_field_needs_user` 时交由用户亲自填写。绝不请求或输出密码、Cookie、Token、请求头、LocalStorage 或其他凭证值。

## 原生应用窗口（只读）

`app-control list` 中带 `native_application` 的应用（如 `shadowrocket`）只开放 L1 只读观察。用户在 Caroline 设置的「调试」区打开开关并选定窗口后，依次执行 `app-control --app <应用> claim` 和 `app-control --app <应用> inspect window`。

返回结构为 `desk.native-window/v1`，节点只含 `ref`、`parent`、`role`、`semantic`、`enabled`、`selected` 及清单预登记的取值令牌（如 `on`、`status_connected`），不含窗口标题、文字原文、节点名称、订阅或凭证。未开放的信息不要尝试通过截图、OCR、AppleScript 或坐标点击获取。用户操作窗口时租约暂停，空闲后重新 `inspect`；窗口关闭、进程重启或身份变化会导致租约撤销，需请用户重新选定窗口。原生应用不提供任何写动作。

## 导出可复用步骤

流程跑通后，可按以下三条命令导出、重放或固化为本地技能：

- `app-control sequence capture > seq.json`：导出本会话中可移植的成功动作（仅保留 `selector`/`locator` 目标，不含一次性 `node_id` 和表单值）。
- `app-control sequence run seq.json --run-id <稳定标识>`：按原有审批与回执规则重放。
- `app-control sequence skill <名字> seq.json`：固化为本地技能。

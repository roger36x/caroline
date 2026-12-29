# 开发与验证

在源码仓工作前读取 AGENTS.md，并盘点整个共享树。未提交改动可能属于其他会话；按文件和 hunk 确认范围，不覆盖或批量恢复。

## 本地入口

最低 Python 为 3.11。源码开发可显式使用合格的本机原生解释器；发行安装固定使用 Caroline 托管 Python 3.12.14。`caroline prepare` 准备托管 Python、固定的 PyYAML/Pillow 与兼容架构 Node，不改系统解释器。测试环境在所选解释器的虚拟环境中执行 `python3 -m pip install -r scripts/dev/python-test-requirements.txt`，安装固定的运行依赖与 pytest，不能借用另一版本 Python 的 site-packages。CI 在 runner 临时目录复用产品的 SHA-256 校验安装入口准备 Python 3.12.14；不依赖 `actions/setup-python` 的 macOS 构建供应。离线 Pi SessionManager 存储测试需要 SDK：CI 另在临时 npm prefix 安装固定的 Pi 1.0.2（禁止安装脚本），不登录、不调用模型；真实引擎与桌面用例仍默认排除。

从源码仓根使用启动器。以下命令分别做声明校验、依赖检查和启动；检查环境后再启动需要的实例，避免重复占用端口。

```bash
bash caroline/bin/caroline validate
bash caroline/bin/caroline deps
bash caroline/bin/caroline ui
```

运行目录与产品源目录分离，见[数据归属](runtime-data.md)。不要通过直接 import ui_server/deskcfg 来探测状态，它们依赖启动参数和进程环境。

## 测试

### 浏览器调度对照（macOS，显式运行）

使用测试解释器执行 `python3 scripts/dev/bench_app_control.py --rounds 30`，再加 `--wake` 对照。脚本编译独立 Swift 入口，使用非持久 WebKit 视图、随机回环端口和临时 Runtime；仅在测试子进程启用实验。结果为单条读取从创建到回执的中位数与 P95（毫秒），首次读取单列，不等同于启动应用或网页加载耗时。`--rounds 1 --fault legacy` 和 `--rounds 1 --fault unavailable` 分别模拟旧后端和等待失败。

`wake_v1` 默认关闭。宿主与后端经 `host/next` 协商后，最多持有一个 `host/wake` 只读等待（上限 2.8 秒）；提示只含应用标识，不代替领取。实际操作仍在 `next_operation` 中检查租约、同资源互斥和重启门禁。旧后端或通道错误须留下诊断，停止唤醒，不能重发已领取的操作。启用前须另验空闲资源、冷启动、断线和对应平台的原生宿主。

在同一个脚本上用 `--cold-pairs 30` 交错启动 60 个独立壳，首读另计进程启动、视图就绪和调用方观察到回执的耗时。Python 测试服务不计入启动时间，不能据此判断安装版冷启动。用 `--idle 1800` 或 `--load 1800`，分别加与不加 `--wake`，每分钟记录壳和 Runtime 的累计 CPU、常驻内存（初始、当前、采样峰值）及唤醒次数，不含 WebKit 辅助进程。负载场景每页目标 10 Hz 更新，每两秒交替顺序读取两个页面和工作台，结束核对更新计数。

`--fault lost-result` 模拟本地合成按钮已触发但回执未保存；`--fault lost-ack` 在保存后丢失 HTTP 确认。独立读取页面点击计数，两者均须为 1。前者保留失败原因并报告 `outcome:unknown`，取消该租约尚未派发的输入；后者应能按原操作号读到成功回执。两者都不得重发写入。

`--cycles 100 --slow-close` 用本机回环测试页走前端标签模型、原生开页、读取、关闭和撤权，逐次核对保留标签与控制状态，最后检查弱引用及回执数量。`--cycles 1 --slow-close --cancel-close` 在回执入库前撤权，原标签必须保留。关闭回执的 `delivery_only` 仅表示请求已接收，不证明标签销毁；以视图和租约状态为准。

`--takeover --rounds 30` 在本地测试后端已领取普通下拉选择、宿主尚未收到响应时注入暂停。另加 `--wake` 验证唤醒模式，`--resume-early` 让恢复确认早于旧响应。逐次核对页面 `change` 计数为零、未更改选项、恢复仍要求重新观察。`stop_ms` 从本机测试管道发出暂停指令计到宿主确认停止新输入，含线程调度，不含手机或用户界面链路。

### 同文档筛选摘要（macOS 实验）

`CAROLINE_FILTER_SUMMARY=1` 仅在独立试验壳中启用，默认关闭，不依赖 `wake_v1`。清单声明不代表宿主已启用；通过 `browser_status` 核对 `host.observe_after=filter_summary_v1`，MCP 收到工具列表变化通知后重新列举。`POST /workbench/app-control/act-observe` 要求顶层 `observe_after`；旧后端不识别该路径时不得退回 `/act` 重试。示例（版本和节点取自刚读到的同一页面）：

```sh
app-control --lease "$lease" act select --expected-version 5:8 --idempotency-key demo-month \
  --input '{"node_id":"5:n2","value":"month","wait_for":{"selector":"#results","state":"visible"}}' \
  --observe-after '{"scope":"#results","max_nodes":12}'
```

结果区只支持唯一 `#id`；起初不可见，原有容器不得替换。摘要最多 40 个按钮、8 KiB，仅同会话内存读取 30 秒。`action_executed` 表示已执行，`condition_met` 只说明后置条件匹配，`effect_verified` 不以可见性推断。摘要不发节点编号，下一次页面输入前须重新 `inspect document`。失败、超时或接管后先按原操作号核实，不得重放。

运行 `scripts/dev/bench_app_control.py --filters --rounds 30`，另加 `--wake --negative-rounds 100` 复测。交错比较普通读页与带摘要的最终回执，用页面独立计数、选项和按钮核验。字节数为序列化的操作回执，不是模型用量。

### 常规回归

日常入口按风险分级：`quick` 做编辑中快速反馈（不启隔离后端），`module` 补上隔离后端启动验收与分拆邻接测试，`full` 跑完整离线回归并执行硬红线仓库卫生检查（`check_public_tree.py --hygiene --reviewed`，仅拦私钥、真凭证令牌与禁止目录/后缀，内部与公开仓一致），`public` 执行完整公开树复核（`check_public_tree.py --reviewed`，GitHub CI 同步运行），`release` 在 `full` 基础上追加 `--native` 协议慢测与 8 个核心端到端桌面冒烟集（`--desktop-smoke`），完整 72 项视觉/布局桌面回归通过 `desktop` 显式运行。

公开树复核清单 `scripts/public-tree-review.json` 采用 schema 2：文本文件按命中集合摘要（`findings_sha256`）登记，只改动无关代码或文案不会失效，新增或变更命中仍失败关闭；所有二进制文件（含图标、字体等）仍按整文件 SHA-256 逐项登记，保留截图脱敏与第三方图标授权复核。不安全路径与禁止目录始终阻断。

`module/full/release` 在进入 pytest 前先检查 Python 下限、前端静态规则及真实后端隔离启动（含 `/caroline-probe` 身份核验、页面入口、空会话创建和 `shepherd status --offline`）；后端导入失败会在进入 pytest 之前阻断。隔离验收不发送模型请求，不使用开发者凭证，也不运行后台安排或 Bot。pytest 按文件隔离，单套最多 4 路，重叠选集自动去重。

```bash
bash scripts/dev/refactor-gate.sh quick    # 编辑中：前端静态检查 + 当前 Git 改动的直接测试
bash scripts/dev/refactor-gate.sh module   # 功能完成：加跑隔离后端验收 + 分拆模块的邻接测试
bash scripts/dev/refactor-gate.sh full     # 准备合并：硬红线卫生检查 + 离线全量门禁
bash scripts/dev/refactor-gate.sh public   # 准备推公开仓：完整公开树启发式复核
bash scripts/dev/refactor-gate.sh release  # 准备发布：full + 原生协议慢测 + 核心桌面冒烟集
bash scripts/dev/refactor-gate.sh desktop  # 显式全量桌面验收：可能显示窗口和程序坞图标
```

需要精确定位时，可直接使用底层运行器：

```bash
python3 scripts/dev/run-tests.py caroline/tests/test_deploy_diagnostics.py
python3 scripts/dev/run-tests.py --changed --list
python3 scripts/dev/run-tests.py --module --list
python3 scripts/dev/run-tests.py --native --list
python3 scripts/dev/run-tests.py --desktop-smoke --list  # 核心桌面冒烟集
python3 scripts/dev/run-tests.py --desktop --list        # 全部桌面用例，仅列出
python3 scripts/dev/run-tests.py --desktop               # 显式运行，固定单路
```

运行器需要 pytest。日常改动从 `quick` 开始；跨分拆文件、公共契约或风险边界的功能完成后运行 `module`；同一代码快照已通过的层级不重复运行。`full` 每个待合并快照一次，`release` 每个待发布快照一次。权限、安全、恢复、更新安装、数据迁移等高风险变更即使选集较小，也应显式补对应测试文件。

同一系统用户下的所有检出共用 6 个测试名额，每个测试进程占一个，`--native` 和 `--desktop` 也占。名额是 `~/.cache/caroline-dev/test-slots` 下的文件锁，由测试进程持有，进程退出后自动释放，不需要手工清理。占满时显示“正在等名额”，排队不计入单文件超时，但会计入整套耗时。目录不可用时直接报错。未包含此机制的旧检出和直接运行的 pytest 不受约束。

不要直接将所有 pytest 模块放进一个进程替代正式门禁；原生进程、端口、全局生命周期及更新状态需隔离，混跑失败不能直接归因于待发布代码。

Windows CI 在单一 Job 内完成双 UTF-8 模式验证：`PYTHONUTF8=0`（Windows 默认本地编码）执行 `refactor-gate.sh full` 与 `release_windows.py` 打包及最终 ZIP 验收，`PYTHONUTF8=1` 执行 `windows_release_gate.py` 的 8 项必测交付专项，避免重复构建原生壳和双跑 658 个测试文件。`PYTHONIOENCODING=utf-8` 仅约束 Python 标准流，不替代文件或子进程编码契约。仓库源码、JSON、合成夹具与 Node JSON 管道必须显式使用 UTF-8；不要在测试入口全局替换默认编码来掩盖运行代码遗漏。`test_utf8_protocol_contracts.py` 补测中文及 emoji，并验证无环境标准流覆盖的历史读取、非法字节拒绝和 CI 双模式合同。

没有测试映射的运行时代码改动会让 `quick/module` 失败，而不是静默放行。纯文档改动可直接返回无需 pytest。`quick/module/full` 与底层默认运行均排除 `desktop` 标记的用例，保留同文件内的静态及后台测试。安装 Playwright 不会自动启用桌面测试；直接 pytest 也默认跳过它们。`--desktop` 与 `--desktop-smoke` 均固定单路，忽略并发参数及环境值，启用浏览器和原生 WebKit 验收。它仍可能影响窗口或程序坞，不承诺无界面。新增浏览器启动或原生窗口用例必须标记 `@pytest.mark.desktop`；无浏览器测试通过不能代替界面验收。真实 CLI、登录与远端连接仍归发布或对应环境验收。

## 交付说明

说明触发问题、最终行为、验证范围与未覆盖场景。不要把存在测试文件写成“测试已通过”，不要把本机检查结果写成“所有用户已恢复”。文档变更检查索引、链接、源码引用和分发边界；不为纯文案增加重复实现的测试。

构建、同步、发布和重启见[交付流程](release.md)。

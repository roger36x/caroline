---
name: chart-report
description: 绘制高可读性的中英文数据图表，并把图文报告稳定嵌入 Caroline 制品预览或飞书云文档。适用于需要从监控、表格或统计数据生成对比图、趋势图并配文输出的场景。
---

# chart-report

用 Python `matplotlib` 生成清晰、高分辨率的统计图表，并按统一规范嵌入本地 Markdown 制品或飞书云文档，避免环境缺失、中文乱码、标注遮挡和图片裂链。

## 1. 环境与字体探测

不同运行环境的默认 `python3` 未必安装 `matplotlib`。画图前先运行环境探测脚本，使用其返回的 Python 路径与中文字体，不要假设默认 `python3` 可用：

```bash
python3 .claude/skills/chart-report/scripts/chart_env.py --check
```

脚本会依次探测具备 `matplotlib` 的 Python 解释器（如当前 `python3`、Homebrew Python、系统 Python）及可用中文字体（`Hiragino Sans GB`、`PingFang SC`、`Heiti TC`、`Noto Sans CJK SC`、`Microsoft YaHei` 等）。若本机均未安装 `matplotlib`，直接如实汇报缺依赖，不静默降级为粗糙文本图。

## 2. 绘图与排版规范

在绘图脚本中可直接复用 `scripts/chart_env.py` 提供的 `apply_report_style()`，并遵守以下硬性要求：

- **画布与清晰度**：白底、`dpi=220`，优先使用单图（约 `11.5×4.8` in）或双联子图（约 `13.2×4.9` in），避免单张图塞入过多系列。
- **减噪排版**：隐藏上边框和右边框（`top`/`right` spine），仅保留浅灰横向网格线（水平条形图保留纵向网格线），开启 `axes.unicode_minus = False`。
- **事实与推演分离**：实测数据用实线，预测或推演数据必须用虚线并在标题或图注中显式注明“推演口径，非实测”；不同单位或不同换算口径（例如两类不可直接相加的资源标卡）不得强行合并求和。
- **直接标数与说明**：关键峰值、阈值线和柱顶数值直接标注在图内；图表底部注明数据来源、时间范围与采样粒度。
- **出图必检（强制）**：每生成或修改一张 PNG，**必须**用读图工具打开检查一遍，确认无文字截断、图例遮挡柱顶数值、注释压线或刻度小数异常后再交付。

## 3. 嵌入 Caroline 本地制品

报告和图片都写入当前助理的制品目录（路径用 `caroline-artifact dir` 查看），图片放在报告旁边的子目录里，用相对于报告文件的路径引用：

```markdown
![图 1：近 7 天水位走势](./report-charts/01-cpu-7d.png)
```

Caroline 的 Markdown 预览会按报告所在目录解析相对路径。报告和图片目录一起移动或复制后，引用仍然有效。不要写 `/workbench/view?...` 这类 Caroline 内部地址，否则报告离开 Caroline 后无法显示图片。

## 4. 嵌入飞书云文档（经用户同意后执行）

创建或更新飞书云文档属于外部写操作，执行前须先得到用户同意。按以下稳定链路插图并核验：

1. **先写正文与结构**：用 `lark-cli docs +create --as user` 创建正文（优先精炼结论、高亮框与短表格，避免大段平铺列表），检查返回 JSON 的 `warnings`。
2. **独立上传并定位图片**：若 `docs +create` 在 Markdown 中引用本地 `@./...` 图片触发 `Invalid resource token` 降级，或需向已有文档补图，改用两步法：
   - 用 `lark-cli docs +media-insert --as user --doc <doc_id> --file <相对CWD图片路径> --align center --caption "<图注>"` 上传图片，获取返回的 `block_id`；
   - 用 `lark-cli docs +update --as user --doc <doc_id> --command block_move_after --block-id <目标章节block_id> --src-block-ids <图片block_id>` 移入对应章节。
3. **回查核验（强制）**：执行 `lark-cli docs +fetch --as user --doc <doc_id> --detail with-ids`，确认所有 `<img>` 块具备有效 `src` token 且位于正确章节顺序后，再将文档链接登记到制品并交付用户。

## 5. 文档精简原则

图表报告面向快速决策：先给总体结论与核心指标，每张图配不超过 2–3 句要点或一张极简对照表，不重复堆砌已在图内标出的明细数字；数据口径、缺失项和推演假设单列一节写清。

---
name: memory
description: 读取 Caroline 项目记忆与流水，请求立即保存本轮要点，或把敏感信息和禁止事项保存在本机。
---

# memory

助理记忆只包含三类内容：系统自动记录的对话与事件流水、`notes/rollup-current.md` 中的当前项目情况，以及 `_sealed` 中仅限本机的敏感信息和禁止事项。主会话不要直接修改前两类内容。

## 读取

用以下命令读取，不要直接打开 `.memory/` 下的文件：

```bash
python3 .claude/skills/memory/scripts/mem_read.py show --id <id>
python3 .claude/skills/memory/scripts/mem_read.py search <关键词> [更多关键词]   # 各词须同时出现
python3 .claude/skills/memory/scripts/mem_read.py search '"精确 短语"' 其他词   # 单引号保留查询中的双引号
python3 .claude/skills/memory/scripts/mem_read.py list [--tier sealed]
caroline-events query [--date YYYY-MM-DD | --since 7d] [--q <关键词>]
caroline-events trace --task <任务号>
caroline-events claims --workflow <助理 id>      # 项目记忆中各事项的状态和办结依据
```

会话上下文已附有当前助理的项目记忆正文、更新时间和编号。这份正文只反映过往记录，不代表实时状态或操作授权；正文缺失或需要核对最新版本时用 `mem_read.py show`，搜索项目记忆或 `_sealed` 用 `mem_read.py search`，查事件流水和原始依据用 `caroline-events query`。原始对话、流水和 `_sealed` 不自动注入；读取本机敏感内容前先确认任务确有需要，输出时去掉无关个人信息，不得外泄。

## 请求立即保存本轮要点

常规记录由 Caroline 在回合后自动完成。用户要求立即记录，或出现必须马上记下的纠正和阻塞问题时，执行：

```bash
python3 .claude/skills/journal/scripts/journal_append.py --request
```

该命令只发出请求，正文不由当前会话编写。用户说“记住”“沉淀到记忆”时，指的都是这一步，不是写入 `_sealed`。请求发出后，项目记忆要等后台整理完才会更新，不要说“已写入项目记忆”。命令报错时，如实说明没有立即保存，不要改用下面的命令代替。

## 保存本机敏感内容

只有必须长期留在本机的敏感信息或禁止事项，才用以下命令写入。`_sealed` 不显示在「项目记忆」中，也不会自动带入以后的对话；项目背景、方案和进展不要写到这里：

```bash
python3 .claude/skills/memory/scripts/mem_add.py \
  --tier sealed --id <kebab-slug> --type user|feedback|project|reference \
  [--source "出处"] [--gaps "仍缺什么"] \
  --summary "一句话" --body "正文"

python3 .claude/skills/memory/scripts/mem_update.py \
  --id <id> [--summary "一句话"] [--source "出处"] [--body "正文"|--body-stdin]

python3 .claude/skills/memory/scripts/mem_lint.py
```

同一事项保持固定编号；已存在时更新原条目，不要重复新建。正文只写可核实的结论，不写分析过程、维护记录或无关个人信息。

## 边界

- 项目进展、决定和用户纠正由系统自动记入流水，再更新项目记忆。
- 非敏感资料留在原平台、助理资料或对应的正式文档中。
- 本说明不涉及 Git 提交、发布或向外部系统同步。

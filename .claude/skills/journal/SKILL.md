---
name: journal
description: 用户要求立即记录，或出现必须马上留存的纠正和阻塞问题时，请求 Caroline 立即保存本轮要点。
---

# journal

正常情况下，Caroline 会在回合结束后自动保存要点。只有用户明确要求立即记录，或出现必须马上记下的纠正和阻塞问题时，才执行：

```bash
python3 .claude/skills/journal/scripts/journal_append.py --request
```

该命令只发出本回合的保存请求，不接收正文。当前会话不要直接编辑记忆文件，也不要自己写保存内容。

较早的记录和项目记忆由系统定期更新，平时不需要手工整理文件。

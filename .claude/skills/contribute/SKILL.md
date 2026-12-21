---
name: contribute
description: 把本机验证过的 Caroline 应用或技能整理进产品源码，供后续版本发布。只准备改动和验证，不自动提交、推送、发布或重启。
---

# contribute

将本机可复用的应用或技能整理进 `caroline` 源码仓，随后续版本发布。

## 存放位置

- **应用：** 清单写入 `frontend/workbench.json` 的 `desktopApps`，页面、图标和依赖放入 `frontend/` 对应目录。
- **技能：** 完整目录放入 `.claude/skills/<name>/`，并配齐英文版 `SKILL.en.md`。
- **不纳入：** 助理、会话、记忆和项目绑定属于用户运行数据，默认不放进源码仓。

## 步骤

1. 从运行态按 `uid` 定位应用，或从技能目录定位技能，确认经过实际使用，不是半成品或占位项。
2. 定位 `caroline` 源码仓：优先取当前 Git 根目录，其次读取 `CAROLINE_SOURCE`，最后检查 `~/work/caroline`。
3. 检查工作树状态。只改本次需要的文件；已有未提交改动可能来自用户或其他会话，不得覆盖，也不要整树暂存。
4. 做最小迁移：保留应用的 `id`、`uid` 与页面接口；依赖须锁定版本并提供可复现的构建入口。源码仓里已有同 `id` 官方应用时，按 `uid` 就地更新，不再新建并列条目。
5. 排查凭证、本机个人路径、具名个人评价、组织评价和合规敏感内容。一旦命中凭证或敏感信息立即停止，不得跳过。
6. 按改动范围运行验证：
   - 应用：运行 `python3 scripts/check_frontend.py`，对改动的 JS 执行 `node --check`；涉及 Excalidraw、Monaco 或阅读器时运行 `bash scripts/dev/build-builtin-apps.sh`。
   - 技能：确认 `SKILL.md` 与 `SKILL.en.md` 均含有效 frontmatter，运行相关测试（如 `test_grounding_wording.py`、`test_prompt_locale.py` 及脚本自身的无副作用测试）。
7. 输出修改文件清单、测试结果和仍需人工复核的风险。不要自动 commit、push、发布、同步运行目录或重启 Caroline。

## 边界

第三方 Git 包仍通过 pkgstore 显式安装，不属于官方内置项。并入源码仓意味着进入产品 Git 历史并影响所有新安装，必须经过人工评审。工作树存在并行改动时，优先写独立文件或最小补丁；无法确认不会覆盖他人改动时，暂停处理该文件。

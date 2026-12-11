---
name: make-workspace
description: 在 Caroline 中新建助理，并设置职责说明和独立工作目录。用于用户希望把一类工作单独建为一个助理时。
---

# make-workspace

在 Caroline 中新建一个助理，登记到运行态注册表 `.workbench/domains.json`。每个助理在左侧栏占一项，拥有自己的职责说明、独立工作目录（`domains/<id>/`）、会话、记忆和挂接应用。

## 步骤

### 1. 确认基本信息

与用户确认以下字段，缺项直接询问，不要自行编造：

- `id`：助理标识，仅限 `a-z0-9_-`，简短稳定（如 `capacity`、`oncall-quality`），不与已有助理重名。
- `name`：左侧栏显示的中文或英文名称（如「容量治理」）。
- `desc`：一句话副标题（可选）。
- `icon`：左侧栏图标，可选 `zap bell shield clipboard activity layers list book monitor code memory`，默认 `layers`。
- 职责说明：该助理负责的工作范围和约束。

### 2. 撰写职责说明

用两三段平实文字说明即可，不套固定模板，涵盖角色定位与权限边界（只读还是可写、有哪些限制）、产出要求与缺数据时的标注方式、覆盖范围，以及常用技能或工具。

示例：

```markdown
# 容量治理

容量治理助手，只读盘点服务、存储与带宽的容量水位和扩容预案覆盖，不直接执行扩缩容操作。

使用已安装的数据技能查询指标与台账；数据缺失时明确标注「无数据」，不自行推算或编造。
```

### 3. 注册助理

将上述信息写入 `workspace.json`（职责说明全文放在 `fivew` 字段中，该字段名为接口约定），然后执行：

```bash
bash .claude/skills/make-workspace/scripts/register_workspace.sh <workspace.json 路径>
```

示例 `workspace.json`：

```json
{
  "id": "capacity",
  "name": "容量治理",
  "desc": "资源水位盘点与扩容建议",
  "icon": "layers",
  "fivew": "# 容量治理\n\n容量治理助手，只读盘点服务、存储与带宽的容量水位……\n"
}
```

注册成功后，刷新或重新进入界面即可在左侧栏看到该助理，独立目录与说明文件会同步建好。之后在该助理下开启的会话默认以该目录为工作目录。

## 迁移到其他设备

助理属于用户运行数据，不打包成官方分发项。如需在其他设备上复用，将该助理目录复制到目标设备的 `domains/` 下，再通过界面导入已有目录即可。

## 边界

- 本技能只建助理，不建应用；建应用另用 `make-app`，并将 `<domain>` 指向这里建好的助理 `id`。
- 不修改仓库分发文件（如 `frontend/workbench.json`），运行态配置只写入 `.workbench/`。
- 如果 `id` 已存在，脚本会直接更新其 `name`、`desc`、`icon` 和职责说明，不会报错。

"""只提供现行 Caroline 文档的入口，不注入正文。"""
from pathlib import Path


PRODUCT_ROOT = Path(__file__).resolve().parents[3]


def navigation(workspace, repositories=(), locale="zh"):
    en = locale == "en"
    lines = ["### Caroline documentation" if en else "### Caroline 资料"]
    # 英文会话指向 caroline-docs/en/;英文手册缺失时回落中文手册。
    rels = ("caroline-docs/en/00-index.md", "caroline-docs/00-index.md") if en else ("caroline-docs/00-index.md",)
    manual = next((root / rel for rel in rels
                   for root in (Path(workspace), PRODUCT_ROOT)
                   if (root / rel).is_file()), None)
    if manual:
        lines.append(f"- User guide: `{manual.resolve()}`." if en
                     else f"- 使用说明：`{manual.resolve()}`。")
    else:
        lines.append("- User guide not found; check the installation first, and do not conclude "
                     "from this that a feature is unsupported." if en
                     else "- 未找到使用说明；请先检查安装内容，不要据此判断功能不支持。")

    seen = set()
    for root in (workspace, *repositories):
        root = Path(root).resolve()
        index = root / "docs/00-index.md"
        # 只识别 Caroline 源码仓，避免把普通项目的 docs 当成 Caroline 开发说明。
        if root in seen or not all(path.is_file() for path in (
                index, root / "manifest.yaml", root / "caroline/lib/grounding/builder.py")):
            continue
        seen.add(root)
        lines.append(f"- Developer documentation: `{index}`." if en else f"- 开发说明：`{index}`。")

    if en:
        lines.append("Read the user guide only when answering a question about Caroline operations, "
                     "features, or configuration that needs documentary support. Pure progress "
                     "queries or result checks do not need the guide, though live state must still "
                     "be verified. Read the relevant section directly when you know it, and check "
                     "the index only when you do not. Reuse content already read in the current "
                     "context unless it is missing or the guide version has changed. Read the "
                     "relevant developer documentation when changing code, troubleshooting, or "
                     "releasing. Historical files explain the past only and are not a basis for "
                     "current actions.")
        return "\n".join(lines)
    lines.append("回答 Caroline 的操作、功能或配置问题且需要文档依据时，再读使用说明；"
                 "只查进度或核对结果时不读，但仍须核实实际状态。"
                 "知道对应章节就直接读，不知道再查目录；"
                 "同一会话上下文里已读且未更新的内容直接复用，缺失或版本变化时重读。"
                 "改代码、排查故障或发布时，按需读开发说明。"
                 "历史文件只供了解过去，不作当前操作依据。")
    return "\n".join(lines)

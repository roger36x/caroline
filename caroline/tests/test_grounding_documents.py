"""目录是唯一主题来源；运行路径、开发范围和四引擎注入保持一致。"""
from pathlib import Path

import pytest

import domains
from grounding import builder, documents


def write(root, name, body=""):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    return path


@pytest.fixture
def installation(tmp_path, monkeypatch):
    product = tmp_path / "product"
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    write(product, "caroline-docs/00-index.md", "# 使用手册\n\n- [安排](arrangements.md)\n")
    write(product, "caroline-docs/arrangements.md", "不应注入的详细正文")
    monkeypatch.setattr(documents, "PRODUCT_ROOT", product)
    return product, workspace


def source_repo(root):
    write(root, "manifest.yaml")
    write(root, "caroline/lib/grounding/builder.py")
    write(root, "docs/00-index.md", "# 开发\n\n- [核心功能盘点](features.md)\n")
    write(root, "docs/features.md", "不应注入的开发正文")
    return root


def test_navigation_only_points_to_current_manual(installation):
    product, workspace = installation
    first = documents.navigation(workspace)
    assert first.startswith("### Caroline 资料\n")
    assert str(product / "caroline-docs/00-index.md") in first
    assert "详细正文" not in first
    assert "主题：" not in first
    write(product, "caroline-docs/00-index.md", "- [新版安排](arrangements.md)\n")
    assert documents.navigation(workspace) == first


def test_document_reading_policy_is_scoped_and_reusable(installation):
    _, workspace = installation
    nav = documents.navigation(workspace)
    for clause in (
        "回答 Caroline 的操作、功能或配置问题且需要文档依据时，再读使用说明",
        "只查进度或核对结果时不读，但仍须核实实际状态",
        "知道对应章节就直接读，不知道再查目录",
        "同一会话上下文里已读且未更新的内容直接复用",
        "缺失或版本变化时重读",
        "改代码、排查故障或发布时，按需读开发说明",
        "历史文件只供了解过去，不作当前操作依据",
    ):
        assert clause in nav
    assert "回答 Caroline 的操作、功能或配置问题前，先读取使用说明" not in nav
    assert "再读取开发说明" not in nav


def test_catalog_contents_are_not_injected(installation):
    product, workspace = installation
    write(product, "caroline-docs/history/old.md")
    write(product, "caroline-docs/00-index.md", "\n".join([
        "- [安排](arrangements.md)", "- [旧方案](history/old.md)",
        "- [缺失文章](missing.md)", "- [外部网站](https://example.com/page.md)",
    ]))
    nav = documents.navigation(workspace)
    assert all(title not in nav for title in ("安排", "旧方案", "缺失文章", "外部网站"))


def test_developer_docs_require_associated_source_not_product(installation, tmp_path):
    product, workspace = installation
    source_repo(product)  # 安装来源恰好是开发 checkout，也不能让所有用户变成 Caroline 开发者。
    ordinary = tmp_path / "unrelated-project"
    write(ordinary, "docs/00-index.md", "# 其他产品文档")
    assert str(ordinary / "docs/00-index.md") not in documents.navigation(workspace, [ordinary])
    source = source_repo(tmp_path / "renamed-checkout")
    nav = documents.navigation(workspace, [source, source])
    assert nav.count(str(source / "docs/00-index.md")) == 1
    assert str(source / "docs/features.md") not in nav
    assert "开发正文" not in nav


def test_direct_source_workspace_receives_development_index(installation, tmp_path):
    source = source_repo(tmp_path / "source")
    assert str(source / "docs/00-index.md") in documents.navigation(source)


def test_missing_manual_is_explicit(installation):
    product, workspace = installation
    (product / "caroline-docs/00-index.md").unlink()
    nav = documents.navigation(workspace)
    assert "未找到使用说明" in nav
    assert str(product / "caroline-docs/00-index.md") not in nav


@pytest.mark.parametrize("engine", ["claude", "codex", "pi", "shepherd:claude"])
@pytest.mark.parametrize("domain", ["", "_desktop", "work:sub"])
def test_navigation_in_constant_once_and_not_scene(installation, monkeypatch, engine, domain):
    _, workspace = installation
    monkeypatch.setattr(domains, "REPO_ROOT", str(workspace))
    monkeypatch.setattr(domains, "_station_segment", lambda *_: "")
    monkeypatch.setattr(domains, "_domain_entry", lambda *_: {})
    nav = builder.constant(str(workspace), domain, engine)
    assert nav.count("### Caroline 资料") == 1
    assert "使用说明" in nav
    policy = documents.navigation(workspace).splitlines()[-1]
    assert nav.count(policy) == 1
    assert "只查进度或核对结果时不读" in nav
    assert "### Caroline 资料" not in domains._grounding_index("work", "scene")


def test_bound_repo_and_external_workflow_paths(installation, monkeypatch, tmp_path):
    _, workspace = installation
    source = source_repo(tmp_path / "source")
    monkeypatch.setattr(domains, "REPO_ROOT", str(workspace))
    monkeypatch.setattr(domains, "_station_segment", lambda *_: "")
    for entry in ({"repos": [{"path": str(source)}]}, {"dir": str(source)}):
        monkeypatch.setattr(domains, "_domain_entry", lambda *_, entry=entry: entry)
        nav = domains._grounding_index("work", "nav")
        assert str(source / "docs/00-index.md") in nav

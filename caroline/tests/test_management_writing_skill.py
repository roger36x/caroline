"""management-writing 技能：中英文说明一致、样例符合规则、篇幅统计无副作用、不含本机或身份信息。"""
import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKILL = ROOT / ".claude/skills/management-writing"
import sys
sys.dont_write_bytecode = True
SPEC = importlib.util.spec_from_file_location("mw_count", SKILL / "scripts/count_chars.py")
COUNT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(COUNT)


def _front(path):
    text = path.read_text(encoding="utf-8")
    m = re.match(r"---\nname: (\S+)\ndescription: (.+)\n---\n", text)
    assert m, path
    return m.group(1), m.group(2)


def test_both_languages_share_name_and_point_to_their_templates():
    zh, en = SKILL / "SKILL.md", SKILL / "SKILL.en.md"
    assert _front(zh)[0] == _front(en)[0] == "management-writing"
    assert "preferences.template.md" in zh.read_text(encoding="utf-8")
    assert "preferences.template.en.md" in en.read_text(encoding="utf-8")
    for name in ("preferences.template.md", "preferences.template.en.md"):
        assert (SKILL / name).is_file()


def test_weekly_sample_meets_default_preferences():
    text = (SKILL / "examples/weekly-report.md").read_text(encoding="utf-8")
    assert 500 <= COUNT.count(text) <= 650
    areas = re.findall(r"^[一二三四五六七八九十]+、", text, re.M)
    items = re.findall(r"^\d+\. \*\*[^*]+\*\*：", text, re.M)
    assert len(areas) == 5 and len(items) == 10
    assert "## 取数与口径" in text


def test_okr_samples_follow_mode_rules():
    draft = (SKILL / "examples/okr-draft.md").read_text(encoding="utf-8")
    assert 3 <= len(re.findall(r"^O\d：", draft, re.M)) <= 5
    assert draft.count("支撑检查") == len(re.findall(r"^O\d：", draft, re.M))
    assert "待确认" in draft
    review = (SKILL / "examples/okr-review.md").read_text(encoding="utf-8")
    assert review.count("| 原定 OKR | 做得好的 | 不足 | 评分 |") == review.count("\n## ") - 1
    scores = re.findall(r"\| ([^|]+) \|\n", review)
    assert scores and all("建议分" in s or s.startswith("待确认") or s == "评分" for s in scores)


def test_count_stops_at_notes_and_skips_title():
    text = "标题不计\n\n一、方向\n1. **结论**：成功率 97.3%。\n\n## 取数与口径\n- 不计入\n"
    assert COUNT.count(text) == len("方向结论：成功率") + 1 + 1
    assert COUNT.count("Title\n\nShip rate up 12%.\n\n## Open items\nx") == 4


def test_skill_ships_no_local_paths_or_identities():
    banned = re.compile(r"/(?:Users|home)/[A-Za-z]|@[A-Za-z0-9-]+\.(?:com|net|org|cn)|https?://(?!example\.)")
    for path in SKILL.rglob("*"):
        if path.is_file() and "__pycache__" not in path.parts:
            assert not banned.search(path.read_text(encoding="utf-8")), path

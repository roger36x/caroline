from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
CSS = (ROOT / "frontend" / "style.css").read_text(encoding="utf-8")


def test_light_theme_has_requested_ink_steps():
    for token, value in {
        "80": "#333333",
        "75": "#3c3c3c",
        "70": "#464646",
        "50": "#6b6b6b",
        "30": "#b1b1b1",
    }.items():
        assert f"--ink-{token}: {value};" in CSS


def test_light_theme_role_inks_are_scoped():
    expected = (
        'html[data-theme="light"] #panel { --sess-title: var(--ink-80); }',
        'html[data-theme="light"] #panel .term-item .ti-label { color: var(--ink-80); }',
        'html[data-theme="light"] #panel .term-item.active .ti-label { color: var(--ink-100); }',
        'html[data-theme="light"] .proj-fold .pf-name { color: var(--ink-70); }',
        'html[data-theme="light"] .side-sec { color: var(--ink-70); }',
        'html[data-theme="light"] .hs-page .hs-step .hs-step-n { color: var(--ink-80); }',
        'html[data-theme="light"] .hs-page .hs-step-a.cmd { color: var(--ink-75); }',
        'html[data-theme="light"] .hs-page .hs-proc-body .hs-think-body { color: var(--ink-70); }',
        'html[data-theme="light"] .hs-page .hs-status { color: var(--ink-60); }',
        'html[data-theme="light"] .hs-page .hs-status.st-done,\nhtml[data-theme="light"] .hs-page .hs-status.st-error { color: var(--ink-50); }',
        'html[data-theme="light"] .hs-page .hs-tk { background: var(--ink-30); }',
        'html[data-theme="light"] .hs-page .hs-tk.on { background: var(--ink-60); }',
    )
    for rule in expected:
        assert rule in CSS


def test_user_bubble_colors_by_theme_and_gamut():
    # 只覆盖主题变量，避免直接设置气泡背景而压过跨会话变体。
    base = CSS[CSS.index(".hs-page .hs-bubble {"):]
    base = base[:base.index("}")]
    assert "--bubble-bg: var(--user-bubble)" in base
    dark = CSS[:CSS.index('html[data-theme="light"] {')]
    assert "--user-bubble: #1b2531;" in dark
    assert "--user-bubble: color(display-p3 0.113725 0.145098 0.188235);" in dark
    light = CSS[CSS.index('html[data-theme="light"] {'):]
    light, overrides = light.split("\n}", 1)
    assert "--ink-23: #f4f4f4;" in light
    assert "--user-bubble: #e4effb;" in light
    p3 = overrides.split("@media (color-gamut: p3) {", 1)[1].split("\n}", 1)[0]
    assert "@supports (color: color(display-p3 0 0 0))" in p3
    assert 'html[data-theme="light"] { --user-bubble: color(display-p3 0.901961 0.937255 0.980392); }' in p3

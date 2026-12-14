from pathlib import Path

import pytest


CSS = (Path(__file__).parents[2] / "frontend" / "style.css").read_text(encoding='utf-8')


def test_chat_accent_is_scoped_blue():
    start = CSS.index(".overlay-content.hs-page {")
    end = CSS.index("\n}", start)
    rule = CSS[start:end]
    assert "--hs-accent: #8fb5ee" in rule
    assert "--hs-accent-soft: rgba(143,181,238,.35)" in rule
    assert "--accent: var(--hs-accent)" in rule
    assert "--accent-soft: var(--hs-accent-soft)" in rule


def test_light_chat_accent_has_matching_readable_blue():
    selector = 'html[data-theme="light"] .overlay-content.hs-page {'
    start = CSS.index(selector)
    end = CSS.index("\n}", start)
    rule = CSS[start:end]
    assert "--hs-accent: #3968a8" in rule
    assert "--hs-accent-soft: rgba(57,104,168,.25)" in rule


def test_diff_file_paths_follow_their_own_view_colors():
    assert ".hs-page .hs-dfile { color: var(--hs-link-color, var(--accent));" in CSS
    assert ".hs-rv-body .hs-dfile { color: var(--accent);" in CSS
    assert "#aeb8ff" not in CSS


@pytest.mark.desktop
@pytest.mark.parametrize("theme,expected", [("cyan", [109, 143, 200]), ("light", [57, 104, 168])])
def test_reply_and_process_share_link_blue_without_tinting_other_text(theme, expected):
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as pw:
        browser = pw.webkit.launch()
        page = browser.new_page()
        page.set_content(f'<html data-theme="{theme}"><div class="overlay-content hs-page">'
                         '<div class="hs-text md"><a data-link href="#">Link</a>'
                         '<a data-link class="hs-file" href="#">file.py</a><code data-link class="hs-path">path/file.py</code></div>'
                         '<div class="hs-proc-body"><div class="hs-think-body md"><a data-link href="#">Link</a>'
                         '<code data-link class="hs-path">file.py</code><code id="plain-code">uncolored()</code></div>'
                         '<span data-link class="hs-step-a">path/file.py</span>'
                         '<span class="hs-step-a txt">Read <span data-link class="hs-step-path">file.py</span></span>'
                         '<span class="hs-step-a txt webq"><span data-link class="hs-step-locator">site:example.test</span> query</span>'
                         '<span id="command" class="hs-step-a cmd">ls</span><span data-link class="hs-dfile">file.py</span></div>'
                         '<div class="hs-execution-body md"><a data-link href="#">Result</a></div>'
                         '<div class="md"><a id="chat-action" href="#">Chat action</a></div>'
                         '</div><div class="md"><a id="other-page" href="#">Other page</a></div>')
        page.add_style_tag(content=CSS)
        colors = page.evaluate('''() => {
          const canvas = document.createElement('canvas').getContext('2d');
          function color(el) {
            canvas.fillStyle = getComputedStyle(el).color;
            canvas.fillRect(0, 0, 1, 1);
            return Array.from(canvas.getImageData(0, 0, 1, 1).data).slice(0, 3);
          }
          const pick = selector => color(document.querySelector(selector));
          return { links: Array.from(document.querySelectorAll('[data-link]'), color),
            plain: pick('#plain-code'), command: pick('#command'), action: pick('#chat-action'), other: pick('#other-page') };
        }''')
        assert colors['links'] == [expected] * 10
        assert colors['plain'] != expected and colors['command'] != expected
        if theme == "cyan":
            assert colors['action'] == [143, 181, 238]
            assert colors['other'] == [109, 143, 200]
        browser.close()

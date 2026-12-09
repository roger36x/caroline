"""文件浏览器顶栏：用真实宿主、预览与样式，隔离文件和应用接口。"""
from pathlib import Path
import re
from urllib.parse import urlparse

import pytest

FRONTEND = Path(__file__).resolve().parents[2] / "frontend"
INDEX = (FRONTEND / "index.html").read_text(encoding="utf-8")
PAGES = (FRONTEND / "app-pages.js").read_text(encoding="utf-8")


def _shell(block_id, closing):
    start = INDEX.index(f'id="{block_id}"')
    return INDEX[INDEX.rindex("<", 0, start):INDEX.index(closing, start) + len(closing)]


def _function(name):
    return re.search(rf"\nfunction {name}\(.*?\n}}", PAGES, re.S).group()


@pytest.mark.desktop
@pytest.mark.parametrize("width,theme", [(1120, "cyan"), (390, "light")])
def test_file_browser_has_one_header_with_working_file_actions(width, theme):
    playwright = pytest.importorskip("playwright.sync_api")
    shell = (
        f'<!doctype html><html data-theme="{theme}"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<link rel="stylesheet" href="/style.css"><link rel="stylesheet" href="/file-browser-toolbar.css">'
        '<div id="app"><main id="main"><div id="main-stage"><div id="overlay" class="app-page open">'
        + _shell("overlay-head", "</header>") + '<div id="overlay-body"></div></div></div>'
        + _shell("app-side", "</aside>") + '</main></div>'
    )
    assets = {"/workbench/page": "pages/file-browser.html", **{f"/{p}": p for p in (
        "style.css", "file-browser-toolbar.css", "app-files.js", "vendor/markdown-it.min.js",
        "icons/right-arrow.png",
    )}}

    def respond(route):
        path = urlparse(route.request.url).path
        if path == "/":
            route.fulfill(content_type="text/html", body=shell)
        elif path in assets:
            route.fulfill(path=FRONTEND / assets[path])
        elif path == "/workbench/fs":
            route.fulfill(content_type="text/plain", body="# Example\n\n[Next file](next.md)")
        else:
            route.abort()

    with playwright.sync_playwright() as pw:
        browser = pw.webkit.launch()
        page = browser.new_page(viewport={"width": width, "height": 680}, has_touch=width < 500)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.route("**/*", respond)
        page.goto("http://file-browser.test/")
        page.add_script_tag(url="/app-files.js")
        page.add_script_tag(content="""
const pages = [], $ = (s) => document.querySelector(s);
const persistPages = () => {};
function showOverlay(p) { p.el.style.display = ''; setOverlayTitle(p); }
const _appSideParts = () => ({title: $('#app-side-title'), side: $('#app-side')});
const renderSideFullActions = () => {};
window.openedFiles = [];
fileOpenCandidates = () => [{key:'test-ide', label:'IDE', handler:'ide'}];
openFileInApp = (...args) => { window.openedFiles.push(args); };
""" + _function("openContentPage") + _function("setOverlayTitle") + _function("_sideTitle"))
        path = "sample/notes/deeply/nested/project/initial-preview.md"
        page.evaluate("path => { openFileBrowser('_desktop', path); }", path)
        head = page.locator("#overlay-head")
        toolbar = head.locator("#fbr-toolbar")
        expect = playwright.expect
        expect(toolbar.locator(".fbr-current")).to_have_text("initial-preview.md")
        crumb = toolbar.locator("#crumb")
        omission = crumb.locator(".fbr-omission")
        full_path = toolbar.locator("#fbr-full-path")
        expect(crumb).to_have_attribute("aria-label", "Caroline / " + " / ".join(path.split("/")))
        expect(crumb.locator(".fbr-middle")).to_be_hidden()
        expect(omission).to_be_visible()
        expect(crumb.locator(".fbr-root")).to_have_text("Caroline")
        expect(full_path).to_be_hidden()
        action_box = toolbar.locator("#open-with").bounding_box()
        if width > 500:
            crumb.hover()
        else:
            crumb.focus()
            page.keyboard.press("Enter")
        expect(crumb).to_have_attribute("aria-expanded", "true")
        expect(full_path).to_be_visible()
        assert full_path.locator(".fbr-full-segment").all_inner_texts() == ["Caroline", *path.split("/")]
        assert toolbar.locator("#open-with").bounding_box() == action_box
        assert full_path.bounding_box()["width"] <= toolbar.bounding_box()["width"] + 1
        if width > 500:
            full_path.hover()
            expect(crumb).to_have_attribute("aria-expanded", "true")
            page.mouse.move(360, 360)
        else:
            page.keyboard.press("Escape")
        expect(full_path).to_be_hidden()
        expect(crumb).to_have_attribute("aria-expanded", "false")
        if width < 500:
            crumb.tap()
            expect(full_path).to_be_visible()
            crumb.tap()
            expect(full_path).to_be_hidden()
        assert "文件浏览器" not in head.inner_text()
        frame = page.frame_locator(".fbr-frame")
        expect(frame.locator("#fbr-toolbar")).to_have_count(0)
        expect(frame.get_by_role("heading", name="Example")).to_be_visible()
        iframe = page.locator(".fbr-frame").bounding_box()
        content = frame.locator("#content").bounding_box()
        header = head.bounding_box()
        action = toolbar.locator("#open-with").bounding_box()
        close = head.locator("#ov-close").bounding_box()
        assert abs(content["y"] - iframe["y"]) <= 1  # iframe 不再预留第二行
        assert abs(content["y"] - header["y"] - header["height"]) <= 1
        assert abs(action["y"] + action["height"] / 2 - close["y"] - close["height"] / 2) <= 1
        first_control = head.locator("#ov-toside:visible, #ov-min:visible").first.bounding_box()
        gap = first_control["x"] - action["x"] - action["width"]
        assert gap >= (14 if width > 500 else 10) - 0.5
        assert toolbar.locator(".fbr-current").bounding_box()["width"] >= 32

        menu_button = toolbar.locator("#open-app-menu")
        menu = toolbar.locator("#open-app-list")
        menu_button.click()
        expect(menu).to_be_visible()
        menu.get_by_role("menuitem", name="IDE").click()  # 点击确认菜单没有被顶栏裁切
        assert page.evaluate("openedFiles") == [["test-ide", "_desktop", path]]
        expect(menu).to_be_hidden()
        menu_button.click()
        page.keyboard.press("Escape")
        expect(menu).to_be_hidden()
        expect(menu_button).to_be_focused()
        menu_button.click()
        frame.locator("#content").click(position={"x": 24, "y": 200})
        expect(menu).to_be_hidden()
        menu_button.click()
        toolbar.locator(".fbr-current").click()
        expect(menu).to_be_hidden()
        frame.get_by_role("link", name="Next file").click()
        expect(toolbar.locator(".fbr-current")).to_have_text("next.md")

        # 没有中间目录时，不额外画省略号。
        page.evaluate("openFileBrowser('_desktop', 'folder/short.md'); void 0")
        expect(toolbar.locator(".fbr-current")).to_have_text("short.md")
        if width > 500:
            expect(omission).to_be_hidden()
            expect(crumb.locator(".fbr-middle")).to_have_text("folder")
            expect(crumb).to_be_disabled()
        page.evaluate("path => { openFileBrowser('_desktop', path); }", path.rsplit("/", 1)[0] + "/next.md")
        expect(toolbar.locator(".fbr-current")).to_have_text("next.md")

        if width > 500:
            page.evaluate("""() => {
              const p = fileBrowserPage();
              $('#app-side-body').appendChild(p.el);
              $('#app-side').hidden = false;
              _sideTitle(p, 1);
            }""")
            side = page.locator("#app-side-head #fbr-toolbar")
            expect(side.locator(".fbr-current")).to_have_text("next.md")
            side.locator("#open-app-menu").click()
            side.get_by_role("menuitem", name="IDE").click()
            assert page.evaluate("openedFiles.at(-1)[2]").endswith("/next.md")
        assert not errors
        browser.close()

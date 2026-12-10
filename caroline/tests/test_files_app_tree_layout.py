"""IDE 桌面及手机文件树密度、缩进、开合、Seti 与搜索触控高度。"""
from pathlib import Path
import mimetypes
from urllib.parse import parse_qs, urlsplit

import pytest

pytestmark = pytest.mark.desktop
ROOT = Path(__file__).resolve().parents[2]
FRONT = ROOT / "frontend"
LONG_NAME = "很长的文件名称-用于检查省略而不撑宽侧栏.md"
ITEMS = {
    "": [
        {"name": ".claude", "path": ".claude", "type": "dir", "has_children": True},
        {"name": "docs", "path": "docs", "type": "dir", "has_children": True},
        {"name": "empty", "path": "empty", "type": "dir", "has_children": False},
        {"name": "README.md", "path": "README.md", "type": "file"},
        {"name": LONG_NAME, "path": LONG_NAME, "type": "file"},
    ],
    "docs": [
        {"name": "reference", "path": "docs/reference", "type": "dir", "has_children": True},
        {"name": "guide.md", "path": "docs/guide.md", "type": "file"},
    ],
    "docs/reference": [{"name": "intro.md", "path": "docs/reference/intro.md", "type": "file"}],
}


@pytest.fixture(scope="module")
def browser():
    pw = pytest.importorskip("playwright.sync_api")
    with pw.sync_playwright() as p:
        instance = p.webkit.launch()
        yield instance
        instance.close()


def open_ide(context):
    page = context.new_page()

    def route(request):
        url = urlsplit(request.request.url)
        query = parse_qs(url.query)
        if url.path == "/workbench/fs":
            if "file" in query:
                request.fulfill(content_type="text/plain", body="# Example\n")
            elif "q" in query:
                word = query["q"][0]
                request.fulfill(json={"items": [it for group in ITEMS.values() for it in group if word in it["name"]]})
            elif "grep" in query:
                request.fulfill(json={"items": []})
            else:
                request.fulfill(json={"items": ITEMS.get(query.get("path", [""])[0], [])})
            return
        target = FRONT / url.path.lstrip("/")
        if target.is_file() and target.resolve().is_relative_to(FRONT):
            request.fulfill(path=str(target), content_type=mimetypes.guess_type(target.name)[0]
                            or "application/octet-stream")
        else:
            request.fulfill(status=404, body="Test resource not found")

    page.route("https://tree.test/**", route)
    page.goto("https://tree.test/pages/files.html?domain=fixture")
    page.wait_for_selector('#tree [data-path="docs"]', state="attached")
    return page


def test_desktop_divider_highlight_tracks_drag(browser):
    context = browser.new_context(viewport={"width": 1080, "height": 720})
    try:
        page = open_ide(context)
        divider = page.locator('#divider')
        def mark():
            return divider.evaluate("e => { const s = getComputedStyle(e, '::after'); return [s.width, s.left, s.borderRadius, s.backgroundColor]; }")
        active = ['4px', '1px', '2px', 'rgb(0, 127, 212)']
        box = divider.bounding_box()
        assert box['width'] == 6 and mark()[-1] == 'rgba(0, 0, 0, 0)'
        divider.hover()
        assert mark() == active and divider.bounding_box() == box
        page.mouse.down()
        # 超过最大侧栏宽度，指针离开命中区，高亮仍须跟着分隔条。
        page.mouse.move(850, 100)
        assert box['x'] < divider.bounding_box()['x'] < 850 - box['width']
        assert mark() == active
        page.mouse.up()
        assert mark()[-1] == 'rgba(0, 0, 0, 0)'
    finally:
        context.close()


def row(page, path):
    return page.locator(f'#tree [data-path="{path}"]')


def metrics(locator):
    return locator.evaluate("""async el => {
      await Promise.all(el.getAnimations({subtree:true}).map(a => a.finished.catch(() => {})));
      const s = getComputedStyle(el), tree = el.closest('#tree'), t = getComputedStyle(tree);
      const arrow = el.querySelector('.tw svg'), a = arrow.getBoundingClientRect();
      const folder = el.dataset.type === 'dir';
      const name = el.querySelector('.nm,.name'), n = getComputedStyle(name);
      return {height:el.getBoundingClientRect().height, font:s.fontFamily, size:s.fontSize,
        weight:s.fontWeight, line:s.lineHeight, gap:s.gap, indent:s.paddingLeft,
        radius:s.borderRadius, margin:s.marginLeft, treePadding:t.padding,
        nameLine:n.lineHeight, ellipsis:n.textOverflow, nowrap:n.whiteSpace,
        arrowWidth:folder ? Math.round(a.width * 1000) / 1000 : null,
        arrowHeight:folder ? Math.round(a.height * 1000) / 1000 : null, fill:arrow.getAttribute('fill'),
        stroke:arrow.getAttribute('stroke'), strokeWidth:arrow.getAttribute('stroke-width'),
        path:arrow.querySelector('path').getAttribute('d')};
    }""")


@pytest.mark.parametrize("theme", ["dark", "light"])
@pytest.mark.parametrize("width", [1280, 700])
def test_tree_keeps_row_density_and_aligns_child_file_icons_with_parent_labels(browser, theme, width):
    context = browser.new_context(viewport={"width": width, "height": 800}, color_scheme=theme)
    ide = open_ide(context)
    assert ide.locator("html").get_attribute("data-theme") == theme
    parent = metrics(row(ide, "docs"))
    assert (parent["height"], parent["weight"], parent["arrowWidth"]) == (22, "400", 12)
    row(ide, "docs").click()
    row(ide, "docs/reference").wait_for(state="visible")
    row(ide, "docs/reference").click()
    row(ide, "docs/reference/intro.md").wait_for(state="visible")
    for path, indent in (("docs/reference", "20px"), ("docs/reference/intro.md", "33px"), (LONG_NAME, "7px")):
        m = metrics(row(ide, path))
        assert (m["height"], m["indent"], m["ellipsis"]) == (22, indent, "ellipsis")

    def name_offset(loc):
        return loc.evaluate("el => el.querySelector('.nm').getBoundingClientRect().left - el.getBoundingClientRect().left")

    # 根级文件保留原位置；有父目录的文件，其图标与父目录文字同列。
    assert row(ide, "docs").locator(".tw.open").count() == 1
    assert row(ide, "docs").locator("img,.ic").count() == 0
    assert row(ide, "README.md").locator(".tw.leaf").evaluate("el => getComputedStyle(el).display") == "none"
    assert row(ide, "README.md").locator(".ic").bounding_box()["x"] == row(ide, "docs").locator(".tw").bounding_box()["x"]
    assert name_offset(row(ide, "README.md")) - name_offset(row(ide, "docs")) == 4
    for folder, file in (("docs", "docs/guide.md"), ("docs/reference", "docs/reference/intro.md")):
        assert row(ide, file).locator(".ic").bounding_box()["x"] == row(ide, folder).locator(".nm").bounding_box()["x"]
    assert row(ide, "docs/reference").locator("img,.ic").count() == 0
    glyph = row(ide, "README.md").locator(".seti-file-icon")
    assert glyph.evaluate("el => getComputedStyle(el).fontFamily").strip('"') == 'Caroline Seti'
    assert glyph.evaluate("el => getComputedStyle(el).fontSize") == "16px"
    assert row(ide, "empty").locator(".tw.empty").evaluate("el => getComputedStyle(el).opacity") == "0"
    assert name_offset(row(ide, "empty")) == name_offset(row(ide, "docs"))
    row(ide, "docs").click()
    assert row(ide, "docs/reference/intro.md").is_hidden()
    assert ide.locator("#tree").evaluate("el => el.scrollWidth <= el.clientWidth")
    context.close()


@pytest.mark.parametrize('scheme,type_color', [('dark', 'rgb(78, 201, 176)'), ('light', 'rgb(130, 80, 223)')])
def test_python_headers_use_theme_type_color(browser, monkeypatch, scheme, type_color):
    source = ('class AcpError(RuntimeError): pass\n'
              'class RemoteError(AcpError, Other): pass\n'
              'class Connection: pass\n'
              'class Dynamic(factory(Base)): pass\n'
              'x = Connection  # class CommentOnly: pass\n'
              'text = "class StringOnly: pass"\n'
              'doc = """\nclass DocOnly: pass\n"""\n')
    monkeypatch.setitem(ITEMS, '', ITEMS[''] + [dict(name='example.py', path='example.py', type='file')])
    context = browser.new_context(viewport={'width': 1100, 'height': 800}, color_scheme=scheme)
    page = open_ide(context)
    page.route('**/workbench/fs?**file=1', lambda r: r.fulfill(content_type='text/plain', body=source))
    row(page, 'example.py').click()
    spans = page.locator('#ed .view-line span[class]')
    page.wait_for_function('(color) => [...document.querySelectorAll("#ed .view-line span[class]")].some(s => s.textContent.includes("RuntimeError") && getComputedStyle(s).color === color)', arg=type_color, timeout=4000)
    colored = spans.evaluate_all('(els,color) => els.filter(s => getComputedStyle(s).color === color).map(s => s.textContent.trim())', type_color)
    assert colored == ['AcpError', 'RuntimeError', 'RemoteError', 'AcpError', 'Other', 'Connection', 'Dynamic']
    context.close()


def test_sticky_folder_and_live_status(browser, monkeypatch):
    monkeypatch.setitem(ITEMS, 'docs', ITEMS['docs'] + [dict(name=f'{i}.md', path=f'docs/{i}.md', type='file') for i in range(60)])
    context = browser.new_context(viewport={'width': 880, 'height': 720}, color_scheme='dark')
    page = open_ide(context)
    assert page.locator('#activity-rail').count() == 0
    toggle = page.locator('#bar #m-side')
    toggle.click()
    assert page.locator('#side').is_hidden()
    toggle.click()
    search = page.locator('#explorer-head #toggle-search')
    search.click()
    assert page.locator('#q:focus').is_visible()
    page.keyboard.press('Escape')
    assert search.evaluate('el => el === document.activeElement')
    assert page.locator('#q').is_hidden()
    root = page.locator('#workspace-head')
    root.click()
    assert row(page, 'docs').is_hidden()
    root.click()
    row(page, 'docs').click()
    row(page, 'docs/guide.md').click()
    assert page.locator('#eol-status').inner_text() == 'LF'
    assert 'markdown' in page.locator('#language-status').inner_text().lower()
    page.keyboard.press('ArrowRight')
    assert page.locator('#cursor-status').inner_text() == '行 1，列 2'
    top = page.locator('#tree').evaluate('async e => { e.scrollTop = 200; await new Promise(requestAnimationFrame); return e.getBoundingClientRect().top }')
    assert abs(row(page, 'docs').bounding_box()['y'] - top) <= 1
    assert 174 <= page.locator('#side').bounding_box()['width'] <= 180
    context.close()


def test_desktop_tab_and_path_geometry(browser):
    context = browser.new_context(viewport={'width': 700, 'height': 800})
    page = open_ide(context)
    row(page, 'README.md').click()
    row(page, 'docs').click()
    row(page, 'docs/guide.md').click()
    active = page.locator('.tab.on')
    assert active.locator('.tb-n').inner_text() == 'guide.md'
    assert page.locator('#tabs-clip').bounding_box()['height'] == 32
    # 滚动区向下多出 12px 由外层裁掉，覆盖式滚动条落在可见区之外。
    assert page.locator('#tabs').bounding_box()['height'] == 44
    assert active.bounding_box()['height'] == 32
    assert page.locator('#tabs-clip').evaluate('e => getComputedStyle(e).overflow') == 'hidden'
    assert active.evaluate('e => getComputedStyle(e).fontSize') == '13px'
    assert active.locator('.tb-x').bounding_box()['width'] == 16
    assert page.locator('#bar').bounding_box()['height'] == 22
    assert page.locator('#crumb').get_attribute('title') == 'docs/guide.md'
    assert page.locator('#crumb .seg').all_text_contents() == ['docs', 'guide.md']
    page.keyboard.type('edited')
    page.locator('.tab.on.dirty').wait_for()
    page.once('dialog', lambda dialog: dialog.dismiss())
    active.locator('.tb-x').click()
    assert page.locator('.tab').count() == 2
    assert page.locator('#bar').get_by_role('button', name='差异').count() == 0
    assert page.locator('#btn-save').is_visible() and page.locator('#btn-cancel').is_visible()
    contour = active.evaluate("el => {const s = getComputedStyle(el, '::before'); return [s.borderImageSource, s.borderImageSlice, s.pointerEvents]}")
    assert 'tab-outline.svg' in contour[0] and 'fill' in contour[1] and contour[2] == 'none'
    assert page.locator('.tab.on.dirty').is_visible()
    context.close()


@pytest.mark.parametrize("theme", ["dark", "light"])
@pytest.mark.parametrize("size,touch", [((1280, 800), False), ((700, 800), False),
                                      ((320, 640), True), ((390, 844), True), ((844, 390), True)])
def test_search_field_visual_size_focus_and_search_behavior(browser, theme, size, touch):
    context = browser.new_context(viewport={"width": size[0], "height": size[1]},
                                  is_mobile=touch, has_touch=touch, color_scheme=theme,
                                  device_scale_factor=2)
    page = open_ide(context)
    if touch and not page.locator("body").evaluate("el => el.classList.contains('side-open')"):
        page.locator("#m-side").tap()
    if not touch:
        assert page.locator('#search-field').is_hidden()
        page.locator('#toggle-search').click()
    field = page.locator("#search-field")
    field.wait_for(state="visible")
    page.locator('#side').evaluate('el => Promise.all(el.getAnimations().map(a => a.finished))')
    q = page.get_by_role("searchbox", name="搜索文件与内容")
    assert field.bounding_box()["height"] == (40 if touch else 26)
    if not touch:
        assert page.locator('.search-caption').is_visible()
        assert page.locator('#search-empty').is_visible()
        assert page.locator('#workspace-head').is_hidden()
        assert page.locator('#clear-search').is_disabled()
    visual = q.evaluate("""el => {
      const s = getComputedStyle(el), r = el.getBoundingClientRect();
      return {font:parseFloat(s.fontSize), visualFont:parseFloat(s.fontSize)*r.width/el.offsetWidth,
        right:r.right, fieldRight:el.closest('label').getBoundingClientRect().right,
        overflow:document.documentElement.scrollWidth > innerWidth};
    }""")
    assert visual["font"] == (16 if touch else 13)
    assert visual["visualFont"] == pytest.approx(16 if touch else 13, abs=.1)
    assert visual["right"] < visual["fieldRight"]
    assert not visual["overflow"]
    q.focus()
    # 焦点线不改变输入位置，也不叠加在原边框上。
    assert q.evaluate("el => el.getBoundingClientRect().right") == visual["right"]
    assert field.evaluate("""(el, touch) => {
      const normal = getComputedStyle(el), focus = getComputedStyle(el, '::after');
      const probe = document.createElement('span'); probe.style.color = 'var(--search-focus-border)';
      el.append(probe);
      const match = (!touch || normal.borderTopColor === 'rgba(0, 0, 0, 0)')
        && focus.borderTopColor === getComputedStyle(probe).color
        && focus.borderTopWidth === (touch ? '0.5px' : '1px')
        && focus.pointerEvents === 'none';
      probe.remove(); return match;
    }""", touch)
    assert q.evaluate("el => getComputedStyle(el).boxShadow") == "none"
    await_search = page.expect_request(lambda request: '/workbench/fs?' in request.url and 'q=guide' in request.url)
    with await_search:
        q.fill("guide")
    page.locator("#results .row").first.wait_for(state="visible")
    assert page.locator("#tree").is_hidden()
    if touch:
        assert page.locator("#results .row").first.bounding_box()["height"] >= 44
    if touch:
        q.fill("")
        assert row(page, 'docs').is_visible()
    else:
        with page.expect_request(lambda r: 'q=guide' in r.url):
            page.get_by_role('button', name='刷新搜索结果').click()
        page.get_by_role('button', name='清空搜索').click()
        assert page.locator('#search-empty').is_visible()
        assert row(page, 'docs').is_hidden()
        assert q.evaluate('e => e === document.activeElement')
    assert page.locator("#results").is_hidden()
    q.fill("用于检查右端文字及光标位置的很长搜索关键词-search-keyword")
    q.press("End")
    assert q.evaluate("el => el.scrollWidth >= el.clientWidth")
    assert not page.locator("#side").evaluate("el => el.scrollWidth > el.clientWidth")
    context.close()


@pytest.mark.parametrize("theme", ["dark", "light"])
@pytest.mark.parametrize("size", [(390, 844), (844, 390)])
def test_touch_tree_keeps_row_density_and_tap_behavior(browser, theme, size):
    context = browser.new_context(viewport={"width": size[0], "height": size[1]}, is_mobile=True,
                                  has_touch=True, device_scale_factor=2, color_scheme=theme)
    page = open_ide(context)
    if not page.locator("body").evaluate("el => el.classList.contains('side-open')"):
        page.locator("#m-side").tap()
    item = row(page, "docs")
    assert item.is_visible()
    assert item.bounding_box()["height"] == 34
    assert metrics(item)["path"] == "m4 2 4 4-4 4"
    assert item.locator("img,.ic").count() == 0
    assert page.locator("#search-field").bounding_box()["height"] == 40
    assert page.locator("#q").bounding_box()["height"] == pytest.approx(38, abs=.1)
    item.tap()
    row(page, "docs/guide.md").wait_for(state="visible")
    row(page, "docs/reference").tap()
    row(page, "docs/reference/intro.md").wait_for(state="visible")
    for path in ("docs/reference", "docs/guide.md", "docs/reference/intro.md", "README.md", LONG_NAME):
        assert row(page, path).bounding_box()["height"] == 34
    assert row(page, "docs/guide.md").locator(".tw.leaf").is_hidden()
    assert metrics(row(page, "docs/reference/intro.md"))["indent"] == "33px"
    item.tap()
    assert row(page, "docs/guide.md").is_hidden()
    assert row(page, "README.md").locator(".seti-file-icon").count() == 1
    assert page.locator("#tree").evaluate("el => el.scrollWidth <= el.clientWidth")
    context.close()

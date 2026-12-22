"""阅读位置在真实 WebKit 中的保存与恢复。

2026-12-22 实见：面板被压到几乎没有高度时，引擎报出整章的 body，阅读器把它当成
新位置存下，重开只能回到章节开头；滚动后立刻关闭也会丢掉最后一段。
"""
import base64
import io
import zipfile

import pytest

from test_model_services_webkit import ROOT, provider_server  # noqa: F401

pytestmark = pytest.mark.desktop
FRAME = "document.getElementById('reader-test')"


def _epub():
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as z:
        z.writestr('mimetype', 'application/epub+zip')
        z.writestr('META-INF/container.xml', '<?xml version="1.0"?><container version="1.0" '
                   'xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile '
                   'full-path="c.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')
        z.writestr('c.opf', '<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="3.0" '
                   'unique-identifier="i"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="i">x'
                   '</dc:identifier><dc:title>Sample</dc:title><dc:language>zh</dc:language></metadata><manifest>'
                   '<item id="n" href="n.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
                   + ''.join(f'<item id="c{i}" href="c{i}.xhtml" media-type="application/xhtml+xml"/>' for i in (1, 2))
                   + '</manifest><spine><itemref idref="c1"/><itemref idref="c2"/></spine></package>')
        z.writestr('n.xhtml', '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">'
                   '<body><nav epub:type="toc"><ol><li><a href="c1.xhtml">One</a></li><li><a href="c2.xhtml">Two</a>'
                   '</li><li><a href="c2.xhtml#end">Notes</a></li></ol></nav></body></html>')
        for i in (1, 2):
            body = ''.join(f'<p>第 {i} 章第 {n} 段。' + '这是用于测试阅读位置的正文。' * 12 + '</p>' for n in range(80))
            z.writestr(f'c{i}.xhtml', f'<html xmlns="http://www.w3.org/1999/xhtml"><head><title>{i}</title></head>'
                       f'<body><h1>Chapter {i}</h1>{body}<h2 id="end">Notes</h2></body></html>')
    return out.getvalue()


def _pdf(pages=12):
    objects = [b'<</Type/Catalog/Pages 2 0 R>>', b'<</Type/Pages/Count %d/Kids[%s]>>' % (
        pages, b' '.join(b'%d 0 R' % (n + 3) for n in range(pages)))]
    objects += [b'<</Type/Page/Parent 2 0 R/MediaBox[0 0 600 800]>>'] * pages
    data, offsets = b'%PDF-1.4\n', []
    for number, body in enumerate(objects, 1):
        offsets.append(len(data))
        data += b'%d 0 obj%sendobj\n' % (number, body)
    table = b''.join(b'%010d 00000 n \n' % offset for offset in offsets)
    return data + b'xref\n0 %d\n0000000000 65535 f \n%strailer<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF' % (
        len(objects) + 1, table, len(objects) + 1, len(data))


@pytest.fixture
def reader(provider_server):  # noqa: F811
    pw = pytest.importorskip('playwright.sync_api')
    if not (ROOT / 'frontend/app-assets/reader/vendor/app.bundle.js').is_file():
        pytest.skip('requires built reader assets')
    with pw.sync_playwright() as runtime:
        browser = runtime.webkit.launch()
        page = browser.new_page(viewport={'width': 1100, 'height': 800})
        page.set_default_timeout(15000)
        page.goto(provider_server, wait_until='domcontentloaded')

        def mount():
            page.evaluate("""() => { document.getElementById('reader-test')?.remove();
              const f = document.createElement('iframe'); f.id = 'reader-test'; f.src = '/pages/reader.html';
              f.style.cssText = 'position:fixed;left:0;top:0;width:1100px;height:800px;border:0;z-index:99999;background:#fff';
              document.body.appendChild(f); }""")
            frame = page.wait_for_selector('#reader-test').content_frame()
            frame.wait_for_function('window.__carolineReader')
            return frame

        def wait_open(frame):
            frame.wait_for_function('__carolineReader.engine && __carolineReader.current')
            page.wait_for_timeout(1200)
            return frame

        def reopen():
            frame = mount()
            frame.locator('.book-card').first.click()
            return wait_open(frame)

        def saved():
            row = page.evaluate("api('/workbench/reader/books')")['books'][0]
            return row['location'], row['fraction'], row['chapter']

        def wheel(times=8):
            page.mouse.move(550, 450)
            for _ in range(times):
                page.mouse.wheel(0, 300)
                page.wait_for_timeout(30)

        frame = mount()
        frame.locator('#file-input').set_input_files({'name': 'sample.epub', 'mimeType': 'application/epub+zip',
                                                      'buffer': _epub()})
        wait_open(frame)
        frame.evaluate("document.querySelector('foliate-view').goToFraction(0.7)")
        page.wait_for_timeout(600)
        wheel()
        page.wait_for_timeout(1300)
        yield page, frame, reopen, saved, wheel
        browser.close()


@pytest.mark.parametrize('size', [('1100px', '0'), ('1100px', '40px'), ('0', '800px')])
def test_collapsed_panel_keeps_the_real_position(reader, size):
    page, _, reopen, saved, _ = reader
    before = saved()
    assert before[1] > 0.7 and before[2] == 'Two'
    page.evaluate("([w, h]) => { const s = %s.style; s.width = w; s.height = h; }" % FRAME, list(size))
    page.wait_for_timeout(1200)
    assert saved() == before
    page.evaluate(FRAME + '.remove()')
    page.wait_for_timeout(500)
    assert saved() == before
    reopen()
    page.wait_for_timeout(800)
    assert abs(saved()[1] - before[1]) < 0.005 and saved()[2] == 'Two'


def test_closing_right_after_a_scroll_keeps_it(reader):
    page, _, reopen, saved, wheel = reader
    reopen()
    before = saved()[1]
    # Read the true position inside the page, then close in the same step: the engine
    # itself only reports a scroll 250 ms after it stops.
    wheel(4)
    shown = page.evaluate("""() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(() => {
      const f = %s, v = f.contentDocument.querySelector('foliate-view'), r = v.renderer;
      const s = v.getSectionFractions(), i = r.getContents()[0].index;
      const at = s[i] + r.start / r.viewSize * (s[i + 1] - s[i]);
      f.remove(); done(at);
    })))""" % FRAME)
    page.wait_for_timeout(700)
    after = saved()[1]
    assert shown > before + 0.005 and abs(after - shown) < 0.005
    reopen()
    page.wait_for_timeout(800)
    assert abs(saved()[1] - after) < 0.005


def test_opening_never_reports_the_chapter_start(reader):
    page, _, _, saved, _ = reader
    before = saved()[1]
    page.evaluate("""() => { const f = document.getElementById('reader-test'); f.dataset.readerState = ''; }""")
    page.evaluate(FRAME + '.contentWindow.location.reload()')
    page.wait_for_timeout(800)
    frame = page.wait_for_selector('#reader-test').content_frame()
    frame.wait_for_function('window.__carolineReader')
    frame.evaluate("""() => { const r = __carolineReader, save = r.scheduleProgressSave.bind(r); window.seen = [];
      r.scheduleProgressSave = (x) => { seen.push(x.fraction); save(x); }; }""")
    if frame.locator('.book-card').first.is_visible():
        frame.locator('.book-card').first.click()
    frame.wait_for_function('__carolineReader.engine')
    page.wait_for_timeout(1000)
    assert all(abs(value - before) < 0.005 for value in frame.evaluate('seen'))


def test_pdf_fills_the_panel_and_keeps_its_page(reader):
    page, frame, reopen, saved, wheel = reader
    frame.locator('#btn-shelf').click()
    frame.locator('#file-input').set_input_files({'name': 'sample.pdf', 'mimeType': 'application/pdf',
                                                  'buffer': _pdf()})
    frame.wait_for_function("__carolineReader.engine?.kind === 'pdf'")
    page.wait_for_timeout(1000)
    # pdf.js adds a measuring canvas to the page; unhidden, it squeezes the book to a strip.
    assert frame.evaluate("document.querySelector('.rd-pdf-scroll').clientHeight") > 600
    wheel(15)
    page.wait_for_timeout(1000)
    before = saved()
    assert before[0] > 1
    page.evaluate(FRAME + ".style.height = '40px'")
    page.wait_for_timeout(900)
    page.evaluate(FRAME + '.remove()')
    page.wait_for_timeout(500)
    assert saved() == before
    reopen()
    assert saved()[0] == before[0]

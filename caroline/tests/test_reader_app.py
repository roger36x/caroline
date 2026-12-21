"""内置纯本地阅读器（EPUB / PDF / MOBI / AZW3 / TXT）契约、落盘书架存储与路由测试。"""
import io
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "caroline" / "lib"))


def read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


class _FakeHandler:
    """供 app.api.handle() 路由测试使用的轻量模拟 Handler。"""

    def __init__(self, body=b"", headers=None, local=True):
        self.rfile = io.BytesIO(body)
        self.wfile = io.BytesIO()
        hdrs = dict(headers or {})
        if body and "Content-Length" not in hdrs:
            hdrs["Content-Length"] = str(len(body))
        self.headers = hdrs
        self._local = local
        self.status = None
        self.resp_headers = {}
        self.json_body = None

    def _lan_local_request(self):
        return self._local

    def _send_json(self, obj, status=200):
        self.status = status
        self.json_body = obj
        return obj

    def send_response(self, status):
        self.status = status

    def send_header(self, k, v):
        self.resp_headers[k] = v

    def end_headers(self):
        pass


class ReaderAppContract(unittest.TestCase):
    def test_workbench_registers_reader_with_ebook_formats(self):
        wb = json.loads(read("frontend/workbench.json"))
        apps = {a["id"]: a for a in wb["desktopApps"]}
        self.assertIn("reader", apps)
        reader = apps["reader"]
        self.assertEqual(reader["page"], "reader")
        self.assertEqual(reader["icon"], "/icons/app-reader.svg")
        self.assertTrue((ROOT / "frontend/icons/app-reader.svg").is_file())
        self.assertEqual(reader["file_open"]["handler"], "reader")
        accept = set(reader["file_open"]["accept"])
        self.assertTrue({"epub", "pdf", "mobi", "azw3", "kf8", "fb2", "cbz", "txt"}.issubset(accept))

    def test_reader_page_has_pure_ui_frosted_toc_drawer_and_vendor_bundles(self):
        html = read("frontend/pages/reader.html")
        self.assertIn('/app-assets/reader/vendor/app.bundle.js', html)
        self.assertIn('id="shelf-view"', html)
        self.assertIn('id="toc-drawer"', html)
        self.assertIn('backdrop-filter: blur(', html)
        self.assertIn('id="typo-pop"', html)
        for theme in ("white", "sepia", "slate", "charcoal"):
            self.assertIn(f'data-theme-pick="{theme}"', html)
        for font in ("serif", "sans", "kai"):
            self.assertIn(f'data-font-pick="{font}"', html)
        # 纯阅读器不含伴读划词栏
        self.assertNotIn('id="rd-selbar"', html)
        self.assertNotIn("caroline-reader-quote", read("frontend/app-pages.js"))
        # 宿主端 Tauri 原生拖放转发给阅读器
        apps_js = read("frontend/app-assets-apps.js")
        self.assertIn("caroline-reader-drop-paths", apps_js)
        self.assertIn("caroline-reader-drag", apps_js)
        for rel in (
            "frontend/app-assets/reader/vendor/app.bundle.js",
            "frontend/app-assets/reader/vendor/pdf.worker.min.mjs",
        ):
            p = ROOT / rel
            self.assertTrue(p.is_file() and p.stat().st_size > 1000, f"missing bundle: {rel}")

    def test_build_scripts_include_reader(self):
        for rel in ("scripts/dev/build_builtin_apps.py", "scripts/dev/build-builtin-apps.sh"):
            body = read(rel)
            self.assertIn("reader/vendor/app.bundle.js", body)
            self.assertIn("reader/vendor/pdf.worker.min.mjs", body)
            self.assertIn("reader/vendor/fonts/reader.css", body)
            for pkg in ("@fontsource-variable/noto-serif-sc", "lxgw-wenkai-webfont"):
                self.assertIn(pkg, body)

    def test_reader_chinese_fonts_are_local_complete_and_split_by_character(self):
        root = ROOT / "frontend/app-assets/reader/vendor/fonts"
        css = (root / "reader.css").read_text(encoding="utf-8")
        faces = re.findall(r"@font-face\s*\{([^}]+)\}", css)
        self.assertEqual(len(faces), css.count("url("))
        self.assertNotIn("local(", css)
        counts = {"Noto Serif SC Variable": 0, "LXGW WenKai": 0}
        missing = {name: set(map(ord, "永天地阅读宋楷体")) for name in counts}
        for face in faces:
            name = re.search(r"""font-family:\s*['"]([^'"]+)""", face)[1]
            counts[name] += 1
            file = re.search(r"""url\(['"]\./([\w-]+\.woff2)['"]\)""", face)[1]
            with (root / file).open("rb") as stream:
                self.assertEqual(stream.read(4), b"wOF2", file)
            ranges = re.findall(r"U\+([0-9a-f]+)(?:-([0-9a-f]+))?", face, re.I)
            self.assertTrue(ranges, file)
            for start, end in ranges:
                missing[name] -= {c for c in missing[name] if int(start, 16) <= c <= int(end or start, 16)}
        for name, count in counts.items():
            self.assertGreater(count, 1, name)
            self.assertFalse(missing[name], name)
        for author in ("google", "lxgw"):
            self.assertIn("SIL OPEN FONT LICENSE", (root / f"OFL-{author}.txt").read_text(encoding="utf-8"))

    def test_assets_wb_view_serves_raw_books_and_wraps_preview_in_reader(self):
        import assets

        with tempfile.TemporaryDirectory() as tmp:
            epub = os.path.join(tmp, "sample.epub")
            pdf = os.path.join(tmp, "doc.pdf")
            txt = os.path.join(tmp, "novel.txt")
            Path(epub).write_bytes(b"PK\x03\x04fake-epub")
            Path(pdf).write_bytes(b"%PDF-1.4\nfake")
            Path(txt).write_text("第一章 开始\n正文内容", encoding="utf-8")

            with mock.patch.object(assets, "REPO_ROOT", tmp), \
                 mock.patch.object(assets, "_view_roots", return_value=[tmp]):
                ct_epub, body_epub = assets._wb_view("sample.epub", raw=True)
                self.assertEqual(ct_epub, "application/epub+zip")
                self.assertEqual(body_epub, b"PK\x03\x04fake-epub")

                ct_pdf, body_pdf = assets._wb_view("doc.pdf", raw=True)
                self.assertEqual(ct_pdf, "application/pdf")
                self.assertEqual(body_pdf, b"%PDF-1.4\nfake")

                ct_txt, body_txt = assets._wb_view("novel.txt", raw=True)
                self.assertIn("text/plain", ct_txt)
                self.assertIn("第一章", body_txt.decode("utf-8"))

                # 非 raw 预览应内嵌 /pages/reader.html，不再把二进制电子书当乱码文本输出
                ct_view, html_view = assets._wb_view("sample.epub", raw=False)
                self.assertIn("text/html", ct_view)
                decoded = html_view.decode("utf-8")
                self.assertIn("/pages/reader.html?path=sample.epub", decoded)

                # 越界路径仍拒绝
                self.assertIsNone(assets._wb_view("../outside.epub", raw=True))


class ReaderStoreTests(unittest.TestCase):
    def test_import_dedup_rename_and_validation(self):
        import reader_store

        with tempfile.TemporaryDirectory() as tmp:
            # 拒绝不支持的格式和空文件
            b, err = reader_store.import_book(tmp, "notes.exe", b"mz")
            self.assertIsNone(b)
            self.assertTrue(err)
            b, err = reader_store.import_book(tmp, "empty.epub", b"")
            self.assertIsNone(b)
            self.assertTrue(err)

            # 首次导入落盘
            payload = b"PK\x03\x04sample-epub-bytes"
            b1, err = reader_store.import_book(tmp, "围城.epub", payload)
            self.assertEqual(err, "")
            self.assertEqual(b1["source"], "library")
            self.assertEqual(b1["filename"], "围城.epub")
            self.assertEqual(b1["title"], "围城")
            saved = Path(reader_store.books_dir(tmp)) / "围城.epub"
            self.assertTrue(saved.is_file())
            self.assertEqual(saved.read_bytes(), payload)

            # 同名同大小直接复用不重复拷贝
            b1_again, err = reader_store.import_book(tmp, "围城.epub", payload)
            self.assertEqual(err, "")
            self.assertEqual(b1_again["id"], b1["id"])

            # 同名不同大小自动编号
            b2, err = reader_store.import_book(tmp, "围城.epub", payload + b"-v2")
            self.assertEqual(err, "")
            self.assertNotEqual(b2["id"], b1["id"])
            self.assertEqual(b2["filename"], "围城-2.epub")

            # 读取原文件
            res = reader_store.read_book_file(tmp, b1["id"])
            self.assertIsNotNone(res)
            self.assertEqual(res[0], "application/epub+zip")
            self.assertEqual(res[1], payload)

    def test_import_local_path_copies_into_books_dir_and_validates(self):
        import reader_store

        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as src_dir:
            src_epub = Path(src_dir) / "拖入测试.epub"
            src_epub.write_bytes(b"PK\x03\x04local-drag-drop")
            src_bad = Path(src_dir) / "notes.dmg"
            src_bad.write_bytes(b"bad")

            b, err = reader_store.import_local_path(tmp, str(src_epub))
            self.assertEqual(err, "")
            self.assertEqual(b["source"], "library")
            self.assertEqual(b["filename"], "拖入测试.epub")
            self.assertTrue((Path(reader_store.books_dir(tmp)) / "拖入测试.epub").is_file())

            # 相对路径、不存在文件、不支持格式均拒绝
            self.assertIsNone(reader_store.import_local_path(tmp, "relative.epub")[0])
            self.assertIsNone(reader_store.import_local_path(tmp, str(Path(src_dir) / "missing.epub"))[0])
            self.assertIsNone(reader_store.import_local_path(tmp, str(src_bad))[0])

    def test_finder_drop_auto_sync_and_manual_delete_cleanup(self):
        import reader_store

        with tempfile.TemporaryDirectory() as tmp:
            bdir = Path(reader_store.books_dir(tmp))
            bdir.mkdir(parents=True, exist_ok=True)
            dropped = bdir / "三体.txt"
            dropped.write_text("第一章 科学边界\n内容", encoding="utf-8")
            (bdir / ".hidden.epub").write_bytes(b"ignored")
            (bdir / "ignore.docx").write_bytes(b"ignored")

            res = reader_store.list_books(tmp)
            self.assertEqual(len(res["books"]), 1)
            book = res["books"][0]
            self.assertEqual(book["title"], "三体")
            self.assertEqual(book["ext"], "txt")
            self.assertEqual(res["books_dir"], str(bdir))

            # 写入封面后再从磁盘手动删除原书，list_books 应自动清理记录和封面
            self.assertEqual(reader_store.save_cover(tmp, book["id"], "image/png", b"\x89PNGfake"), "")
            self.assertIsNotNone(reader_store.read_cover(tmp, book["id"]))

            dropped.unlink()
            res2 = reader_store.list_books(tmp)
            self.assertEqual(res2["books"], [])
            self.assertIsNone(reader_store.read_cover(tmp, book["id"]))

    def test_workspace_reference_does_not_copy_or_delete_external_file(self):
        import reader_store

        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as ext_dir:
            ext_book = Path(ext_dir) / "paper.pdf"
            ext_book.write_bytes(b"%PDF-1.7\ncontent")

            b1, err = reader_store.register_workspace_book(
                tmp, root="", path=str(ext_book), name="paper.pdf", size=ext_book.stat().st_size
            )
            self.assertEqual(err, "")
            self.assertEqual(b1["source"], "workspace")
            # books/ 中没有拷贝副本
            self.assertEqual(list(Path(reader_store.books_dir(tmp)).iterdir()), [])
            # read_book_file 不代理 workspace 文件
            self.assertIsNone(reader_store.read_book_file(tmp, b1["id"]))

            # 重复登记复用同一 ID
            b2, err = reader_store.register_workspace_book(
                tmp, root="", path=str(ext_book), name="paper.pdf", size=ext_book.stat().st_size
            )
            self.assertEqual(err, "")
            self.assertEqual(b2["id"], b1["id"])

            # 移除书架条目后外部原文件完好无损
            self.assertEqual(reader_store.remove_book(tmp, b1["id"]), "")
            self.assertTrue(ext_book.is_file())
            self.assertEqual(reader_store.list_books(tmp)["books"], [])

    def test_update_progress_cover_and_library_remove(self):
        import reader_store

        with tempfile.TemporaryDirectory() as tmp:
            b, err = reader_store.import_book(tmp, "demo.epub", b"PK\x03\x04abc")
            self.assertEqual(err, "")
            bid = b["id"]

            updated, err = reader_store.update_book(tmp, bid, {
                "title": "新标题",
                "author": "作者甲",
                "location": "epubcfi(/6/4!/4/2)",
                "fraction": 1.5,  # 应被截断到 1.0
                "chapter": "第二章",
            })
            self.assertEqual(err, "")
            self.assertEqual(updated["title"], "新标题")
            self.assertEqual(updated["author"], "作者甲")
            self.assertEqual(updated["fraction"], 1.0)
            self.assertEqual(updated["chapter"], "第二章")

            # 封面存取与格式校验
            self.assertTrue(reader_store.save_cover(tmp, bid, "image/svg+xml", b"<svg/>"))
            self.assertEqual(reader_store.save_cover(tmp, bid, "image/jpeg; charset=binary", b"\xff\xd8\xffdemo"), "")
            cov = reader_store.read_cover(tmp, bid)
            self.assertEqual(cov, ("image/jpeg", b"\xff\xd8\xffdemo"))

            # 非法 ID 拒绝
            self.assertIsNone(reader_store.read_book_file(tmp, "../etc/passwd"))
            self.assertIsNone(reader_store.read_cover(tmp, "../etc/passwd"))
            self.assertTrue(reader_store.remove_book(tmp, "../etc/passwd"))

            # 删除 library 书籍会同时清理落盘文件和封面
            book_path = Path(reader_store.books_dir(tmp)) / b["filename"]
            self.assertTrue(book_path.is_file())
            self.assertEqual(reader_store.remove_book(tmp, bid), "")
            self.assertFalse(book_path.is_file())
            self.assertIsNone(reader_store.read_cover(tmp, bid))


class ReaderApiDispatchTests(unittest.TestCase):
    def test_app_api_owns_and_handles_reader_endpoints(self):
        from app import api as app_api
        import deskcfg

        for path in (
            "/workbench/reader/books",
            "/workbench/reader/books/workspace",
            "/workbench/reader/books/import-path",
            "/workbench/reader/books/bk_1234567890ab",
            "/workbench/reader/books/bk_1234567890ab/file",
            "/workbench/reader/books/bk_1234567890ab/cover",
        ):
            self.assertTrue(app_api.owns(path, "GET"), f"owns failed for {path}")

        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as src_dir, \
             mock.patch.object(deskcfg, "DATA_HOME", tmp):
            # 0. 本机绝对路径导入（Tauri 拖拽）：非本机拒绝 403，本机成功
            dropped_file = Path(src_dir) / "dropped.epub"
            dropped_file.write_bytes(b"PK\x03\x04dropped-via-tauri")
            h_remote = _FakeHandler(
                body=json.dumps({"path": str(dropped_file)}).encode("utf-8"),
                local=False,
            )
            app_api.handle(h_remote, "/workbench/reader/books/import-path", "", "POST")
            self.assertEqual(h_remote.status, 403)

            h_local = _FakeHandler(
                body=json.dumps({"path": str(dropped_file)}).encode("utf-8"),
                local=True,
            )
            app_api.handle(h_local, "/workbench/reader/books/import-path", "", "POST")
            self.assertEqual(h_local.status, 200)
            self.assertEqual(h_local.json_body["book"]["filename"], "dropped.epub")
            app_api.handle(_FakeHandler(), f"/workbench/reader/books/{h_local.json_body['book']['id']}", "", "DELETE")
            # 1. 导入书
            h_imp = _FakeHandler(body=b"PK\x03\x04epub-data")
            app_api.handle(h_imp, "/workbench/reader/books", "name=test.epub", "POST")
            self.assertEqual(h_imp.status, 200)
            self.assertTrue(h_imp.json_body["ok"])
            bid = h_imp.json_body["book"]["id"]

            # 2. 列表
            h_list = _FakeHandler()
            app_api.handle(h_list, "/workbench/reader/books", "", "GET")
            self.assertEqual(h_list.status, 200)
            self.assertEqual(len(h_list.json_body["books"]), 1)

            # 3. 读取原文件
            h_file = _FakeHandler()
            app_api.handle(h_file, f"/workbench/reader/books/{bid}/file", "", "GET")
            self.assertEqual(h_file.status, 200)
            self.assertEqual(h_file.resp_headers["Content-Type"], "application/epub+zip")
            self.assertEqual(h_file.wfile.getvalue(), b"PK\x03\x04epub-data")

            # 4. 保存与读取封面
            h_cov_put = _FakeHandler(body=b"\x89PNGcov", headers={"Content-Type": "image/png"})
            app_api.handle(h_cov_put, f"/workbench/reader/books/{bid}/cover", "", "POST")
            self.assertEqual(h_cov_put.status, 200)

            h_cov_get = _FakeHandler()
            app_api.handle(h_cov_get, f"/workbench/reader/books/{bid}/cover", "", "GET")
            self.assertEqual(h_cov_get.status, 200)
            self.assertEqual(h_cov_get.resp_headers["Content-Type"], "image/png")
            self.assertEqual(h_cov_get.wfile.getvalue(), b"\x89PNGcov")

            # 5. 更新进度
            h_upd = _FakeHandler(body=json.dumps({"fraction": 0.42, "chapter": "第三章"}).encode("utf-8"))
            app_api.handle(h_upd, f"/workbench/reader/books/{bid}", "", "POST")
            self.assertEqual(h_upd.status, 200)
            self.assertAlmostEqual(h_upd.json_body["book"]["fraction"], 0.42)

            # 6. 删除
            h_del = _FakeHandler()
            app_api.handle(h_del, f"/workbench/reader/books/{bid}", "", "DELETE")
            self.assertEqual(h_del.status, 200)

            h_list2 = _FakeHandler()
            app_api.handle(h_list2, "/workbench/reader/books", "", "GET")
            self.assertEqual(h_list2.json_body["books"], [])


class ReaderMacosEpubZipImport(unittest.TestCase):
    def test_macos_webkit_zipped_epub_package_is_repacked_as_standard_epub(self):
        import zipfile
        import reader_store

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("__MACOSX/._三体.epub", b"junk")
            zf.writestr("三体.epub/.DS_Store", b"junk")
            zf.writestr("三体.epub/mimetype", b"application/epub+zip")
            zf.writestr("三体.epub/META-INF/container.xml", b"<container/>")
            zf.writestr("三体.epub/OEBPS/ch1.xhtml", b"<html><body>ch1</body></html>")

        with tempfile.TemporaryDirectory() as tmp:
            book, err = reader_store.import_book(tmp, "三体.epub.zip", buf.getvalue())
            self.assertEqual(err, "")
            self.assertIsNotNone(book)
            self.assertEqual(book["filename"], "三体.epub")
            self.assertEqual(book["ext"], "epub")
            self.assertEqual(book["title"], "三体")

            saved = Path(reader_store.books_dir(tmp)) / "三体.epub"
            with zipfile.ZipFile(saved, "r") as out:
                names = out.namelist()
                self.assertEqual(names[0], "mimetype")
                self.assertEqual(out.getinfo("mimetype").compress_type, zipfile.ZIP_STORED)
                self.assertIn("META-INF/container.xml", names)
                self.assertIn("OEBPS/ch1.xhtml", names)
                self.assertFalse(any("__MACOSX" in n or ".DS_Store" in n for n in names))

    def test_zip_wrapping_single_epub_extracts_book(self):
        import zipfile
        import reader_store

        inner = b"PK\x03\x04fake-epub-bytes"
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("__MACOSX/._book.epub", b"junk")
            zf.writestr("folder/book.epub", inner)

        with tempfile.TemporaryDirectory() as tmp:
            book, err = reader_store.import_book(tmp, "download.zip", buf.getvalue())
            self.assertEqual(err, "")
            self.assertEqual(book["filename"], "book.epub")
            saved = Path(reader_store.books_dir(tmp)) / "book.epub"
            self.assertEqual(saved.read_bytes(), inner)

    def test_non_ebook_zip_is_rejected(self):
        import zipfile
        import reader_store

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("notes.md", b"# not a book")

        with tempfile.TemporaryDirectory() as tmp:
            book, err = reader_store.import_book(tmp, "random.zip", buf.getvalue())
            self.assertIsNone(book)
            self.assertIn("电子书", err)

    def test_import_local_path_packs_macos_epub_directory_bundle(self):
        import zipfile
        import reader_store

        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "样本.epub"
            (bundle / "META-INF").mkdir(parents=True)
            (bundle / "OEBPS").mkdir(parents=True)
            (bundle / "mimetype").write_bytes(b"application/epub+zip")
            (bundle / "META-INF" / "container.xml").write_bytes(b"<container/>")
            (bundle / "OEBPS" / "content.opf").write_bytes(b"<package/>")
            (bundle / ".DS_Store").write_bytes(b"junk")

            data_home = Path(tmp) / "data"
            book, err = reader_store.import_local_path(str(data_home), str(bundle))
            self.assertEqual(err, "")
            self.assertEqual(book["filename"], "样本.epub")
            saved = Path(reader_store.books_dir(str(data_home))) / "样本.epub"
            with zipfile.ZipFile(saved, "r") as out:
                self.assertEqual(out.namelist()[0], "mimetype")
                self.assertEqual(out.getinfo("mimetype").compress_type, zipfile.ZIP_STORED)
                self.assertIn("META-INF/container.xml", out.namelist())
                self.assertIn("OEBPS/content.opf", out.namelist())

    def test_frontend_entry_accepts_zip_upload_and_reopens_from_shelf(self):
        entry = read("frontend/app-assets/reader/src/entry.js")
        self.assertIn('if (s.endsWith(".epub.zip")) return "epub";', entry)
        self.assertIn('const UPLOAD_EXTS = new Set([...ACCEPT_EXTS, "zip"]);', entry)
        self.assertIn("if (isZipUpload(file.name))", entry)

    def test_epub_light_callout_boxes_adapt_in_dark_and_sepia_and_reset_in_white(self):
        import re
        import subprocess

        entry = read("frontend/app-assets/reader/src/entry.js")
        self.assertIn('[data-cr-surface="card"]', entry)
        self.assertIn("adaptDocumentSurfaces(item?.doc, t);", entry)
        start = entry.index("function parseCssColor(")
        end = entry.index("class CarolineReader {")
        snippet = entry[start:end]

        js = snippet + r"""
const assert = require('node:assert/strict');
function makeNode(tag, style, inSvg = false) {
  const attrs = new Map();
  return {
    tagName: tag,
    _style: style,
    closest(sel) { return sel === 'svg' && inSvg ? {} : null; },
    setAttribute(k, v) { attrs.set(k, String(v)); },
    getAttribute(k) { return attrs.get(k) ?? null; },
    removeAttribute(k) { attrs.delete(k); },
    hasAnyCr() { return attrs.has('data-cr-surface') || attrs.has('data-cr-border') || attrs.has('data-cr-ink'); },
  };
}
const sidebar = makeNode('DIV', {
  backgroundColor: 'rgb(245, 245, 245)', color: 'rgb(51, 51, 51)',
  borderTopWidth: '1px', borderTopColor: 'rgb(230, 230, 230)',
});
const mutedCard = makeNode('DIV', { backgroundColor: 'rgb(228, 224, 216)', color: 'rgb(51, 51, 51)' });
const transparentWrap = makeNode('DIV', { backgroundColor: 'rgba(0, 0, 0, 0)', color: 'rgb(216, 214, 208)' });
const highlight = makeNode('SPAN', { backgroundColor: 'rgb(255, 250, 205)', color: 'rgb(34, 34, 34)' });
const svgRect = makeNode('RECT', { backgroundColor: 'rgb(255, 255, 255)', color: 'rgb(0, 0, 0)' }, true);
const whiteBox = makeNode('ASIDE', { backgroundColor: 'rgb(255, 255, 255)', color: 'rgb(51, 51, 51)' });
const nodes = [sidebar, mutedCard, transparentWrap, highlight, svgRect, whiteBox];
const doc = {
  defaultView: { getComputedStyle: (el) => el._style },
  body: {
    querySelectorAll(sel) {
      if (sel === '*') return nodes;
      return nodes.filter((n) => n.hasAnyCr());
    },
  },
};

// 深色主题：浅灰底块转深色卡片，浅黄高亮转内联强调，透明容器和 SVG 不动，暗色文字与亮边框适配。
adaptDocumentSurfaces(doc, { scheme: 'dark', bg: '#151516' });
assert.equal(sidebar.getAttribute('data-cr-surface'), 'card');
assert.equal(mutedCard.getAttribute('data-cr-surface'), 'card');
assert.equal(sidebar.getAttribute('data-cr-border'), '1');
assert.equal(sidebar.getAttribute('data-cr-ink'), 'fg');
assert.equal(transparentWrap.getAttribute('data-cr-surface'), null);
assert.equal(highlight.getAttribute('data-cr-surface'), 'inline');
assert.equal(svgRect.getAttribute('data-cr-surface'), null);

// 暖纸主题：纯白/近白底块柔化为暖纸卡片，中等底色卡片保持原样。
adaptDocumentSurfaces(doc, { scheme: 'light', bg: '#f4ede0' });
assert.equal(whiteBox.getAttribute('data-cr-surface'), 'card');
assert.equal(sidebar.getAttribute('data-cr-surface'), 'card');
assert.equal(mutedCard.getAttribute('data-cr-surface'), null);
assert.equal(sidebar.getAttribute('data-cr-ink'), null);

// 素白主题：清空全部适配属性，完全还原原书样式。
adaptDocumentSurfaces(doc, { scheme: 'light', bg: '#fbfbfb' });
assert.equal(nodes.some((n) => n.hasAnyCr()), false);
"""
        out = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=15, encoding="utf-8")
        self.assertEqual(out.returncode, 0, out.stderr)


if __name__ == "__main__":
    unittest.main()

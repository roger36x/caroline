"""会话内的相对文件链接必须以该会话的工作目录为基准。"""
import os
import re
import json
import shutil
import subprocess
import unittest

import _srcmap


ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
CORE = open(os.path.join(ROOT, "frontend", "app-core.js"), encoding="utf-8").read()
CHAT = _srcmap.chat_src()
REFS = open(os.path.join(ROOT, "frontend", "app-chat-refs.js"), encoding="utf-8").read()


@unittest.skipUnless(shutil.which("node"), "需要 Node 执行生产链接处理函数")
class RelativeFileLinkBehavior(unittest.TestCase):
    def run_js(self, assertions):
        router = CORE.split("// 全局链接路由", 1)[1]
        router = router[router.index('document.addEventListener'):].split('}, true);', 1)[0] + '}, true);'
        script = r'''
const assert = require('node:assert/strict');
const vm = require('node:vm');
const opened = [], pages = [], external = [];
let route;
const ctx = {
  URL, location: {origin: 'http://127.0.0.1:7865'},
  document: {addEventListener: (type, fn) => {route = fn;}},
  openPage: href => pages.push(href), openExternal: href => external.push(href),
};
vm.createContext(ctx);
vm.runInContext(REFS, ctx);
vm.runInContext(ROUTER, ctx);
ctx.hsOpenFile = (path, line, source) => opened.push({path, line, source});
function click(href, attrs = {}) {
  const a = {getAttribute: k => (k === 'href' ? href : (attrs[k] ?? null)), textContent: 'link'};
  const ev = {target: {closest: () => a}, prevented: false, stopped: false,
    preventDefault() {this.prevented = true;}, stopPropagation() {this.stopped = true;}};
  route(ev);
  return {a, ev};
}
function code(text, inPre = false) {
  const c = {textContent: text, closest: () => inPre ? {} : null,
    classList: {add() {}}};
  ctx.hsCodePaths({querySelectorAll: () => [c]});
  if (c.onclick) c.onclick();
  return c;
}
'''.replace('vm.runInContext(REFS, ctx)', 'vm.runInContext(' + json.dumps(REFS) + ', ctx)')
        script = script.replace('vm.runInContext(ROUTER, ctx)', 'vm.runInContext(' + json.dumps(router) + ', ctx)')
        result = subprocess.run(["node"], input=script + assertions, capture_output=True, text=True, encoding="utf-8", timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_inline_paths_with_line_numbers_keep_source(self):
        self.run_js(r'''
for (const [text, path, line] of [
  ['docs/a.md:12', 'docs/a.md', '12'], ['README.md:3', 'README.md', '3'],
  ['./src/a.ts:7', './src/a.ts', '7'], ['../a.py:9', '../a.py', '9'],
  ['docs/a.md', 'docs/a.md', ''],
]) {
  const c = code(text);
  assert.deepEqual(opened.pop(), {path, line, source: c});
}
for (const text of ['https://example.com:12', 'javascript:12', 'docs/a.md:no', 'a + b.md:12']) {
  assert.equal(code(text).onclick, undefined, text);
}
assert.equal(code('docs/a.md:12', true).onclick, undefined);
assert.equal(opened.length, 0);
''')

    def test_raw_preview_links_open_as_local_images_without_a_file_lookup(self):
        self.run_js(r'''
const previews = [];
ctx.document.createElement = tag => ({tag, addEventListener(type, fn) {this[type] = fn;},
  setAttribute(key, val) {this[key] = val;}, replaceWith(node) {this.replacement = node;}});
ctx.DeskI18n = {tx: text => text};
ctx.openContentPage = (key, title, glyph, build) => {
  const host = {classList: {add() {}}, append(img) {this.img = img;}};
  build(host);
  previews.push({key, title, img: host.img});
};
const name = '临时子助理 + 图.svg';
const path = encodeURIComponent('/synthetic/artifacts/' + name);
const rel = '/workbench/view?raw=1&path=' + path;
for (const href of [rel, 'http://127.0.0.1:7865' + rel]) {
  const {ev} = click(href);
  assert.ok(ev.prevented && ev.stopped);
  const p = previews.pop();
  assert.equal(p.title, name);
  assert.equal(p.img.tag, 'img');
  assert.equal(p.img.src, rel);
  p.img.error();
  assert.equal(p.img.replacement.role, 'status');
  assert.equal(p.img.replacement.textContent, '读取失败');
}
click('https://example.com' + rel);
assert.deepEqual(pages, ['https://example.com' + rel]);
click(rel.replace('/workbench/view?', '/workbench/view-other?'));
assert.equal(opened.length, 1);
assert.equal(previews.length, 0);
''')

    def test_html_artifact_links_open_in_an_isolated_preview(self):
        self.run_js(r'''
const previews = [];
ctx.document.createElement = tag => ({tag, setAttribute(key, value) {this[key] = value;}});
ctx.openContentPage = (key, title, glyph, build) => {
  const classes = [], children = [];
  build({classList: {add: name => classes.push(name)}, append: child => children.push(child)});
  previews.push({key, title, classes, children});
};
const title = '会话提示区 + 交互样稿.html';
const path = encodeURIComponent('domains/example/artifacts/' + title);
const rel = '/workbench/view?path=' + path;
for (const [href, src] of [[rel, rel],
  ['http://127.0.0.1:7865' + rel + '&root=_desktop#example', rel + '&root=_desktop#example']]) {
  const {ev} = click(href);
  assert.ok(ev.prevented && ev.stopped);
  const p = previews.pop();
  assert.equal(p.title, title);
  assert.equal(p.key, 'hs-preview:' + src);
  assert.deepEqual(p.classes, ['hs-file-page']);
  assert.equal(p.children.length, 1);
  assert.deepEqual(p.children[0], {tag: 'iframe', setAttribute: p.children[0].setAttribute,
    className: 'hs-fp-web', title, sandbox: 'allow-scripts allow-popups',
    src: src.replace(/(#.*)?$/, '&embed=1$1')});
}
assert.equal(opened.length, 0);
const externalHtml = 'https://example.com' + rel;
click(externalHtml);
assert.deepEqual(pages, [externalHtml]);
for (const href of ['/workbench/view?path=',
  rel.replace('/workbench/view?', '/workbench/view-other?')]) {
  assert.equal(ctx.hsOpenLocalPreviewHref(href), false);
}
assert.equal(previews.length, 0);
''')

    def test_non_raw_workbench_view_links_open_without_literal_query_lookup(self):
        self.run_js(r'''
const previews = [], downloads = [], browsers = [];
ctx.document.body = {appendChild(node) { this.last = node; }};
ctx.document.createElement = tag => ({
  tag, style: {}, attrs: {},
  addEventListener(type, fn) { this[type] = fn; },
  setAttribute(key, val) { this[key] = val; this.attrs[key] = val; },
  getAttribute(key) { return this.attrs[key] ?? null; },
  click() { downloads.push({href: this.href, download: this.download, flag: this.attrs['data-caroline-download']}); },
  remove() { this.removed = true; },
  replaceWith(node) { this.replacement = node; },
});
ctx.DeskI18n = {tx: text => text};
ctx.openContentPage = (key, title, glyph, build) => {
  const host = {classList: {add() {}}, append(child) { this.child = child; }};
  build(host);
  previews.push({key, title, child: host.child});
};
ctx.openFileBrowser = (root, path, line, show) => browsers.push({root, path, line, show});

for (const name of ['示例-对照图.png', '图表.svg']) {
  const href = '/workbench/view?path=domains/as-example01/artifacts/' + name;
  const {ev} = click(href);
  assert.ok(ev.prevented && ev.stopped);
  const p = previews.pop();
  assert.equal(p.title, name);
  assert.equal(p.child.tag, 'img');
  const parsed = new URL(p.child.src, 'http://127.0.0.1:7865');
  assert.equal(parsed.pathname, '/workbench/view');
  assert.equal(parsed.searchParams.get('raw'), '1');
  assert.equal(parsed.searchParams.get('path'), 'domains/as-example01/artifacts/' + name);
}
assert.equal(opened.length, 0);

const mdRel = '/workbench/view?path=domains/as-example01/artifacts/%E7%A4%BA%E4%BE%8B-%E8%AE%A1%E5%88%92.md#L12-L20';
click(mdRel);
const mdOpen = opened.pop();
assert.equal(mdOpen.path, 'domains/as-example01/artifacts/示例-计划.md');
assert.equal(mdOpen.line, '12');

click('/workbench/view?root=as-example01&path=artifacts/notes.md#L7');
assert.deepEqual(browsers.pop(), {root: 'as-example01', path: 'artifacts/notes.md', line: '7', show: true});
assert.equal(opened.length, 0);

click('/workbench/view?path=domains/as-example01/artifacts/示例-对照图.png&download=1');
assert.equal(downloads.length, 1);
assert.equal(downloads[0].download, '示例-对照图.png');
assert.equal(downloads[0].flag, '1');
assert.equal(opened.length, 0);
const synthetic = click('/workbench/view?path=x.png&download=1', {'data-caroline-download': '1'});
assert.equal(synthetic.ev.prevented, false);
''')

    def test_resolve_file_falls_back_to_desktop_workspace_root(self):
        self.run_js(r'''
const seen = [];
ctx.api = async (url) => {
  seen.push(url);
  if (url === '/workbench/domains') return [{id: 'as-1', repos: [{path: '/repo/main'}]}];
  if (url.includes('root=_desktop') && url.includes('domains%2Fas-1%2Fartifacts%2Fdoc.md')) return '# ok';
  throw new Error('404');
};
(async () => {
  const loc = await ctx.hsResolveFile('domains/as-1/artifacts/doc.md', null);
  assert.equal(loc.root, '_desktop');
  assert.equal(loc.rel, 'domains/as-1/artifacts/doc.md');
  assert.ok(seen.some(u => u.includes('root=_desktop')));
})().catch(e => { console.error(e); process.exit(1); });
''')

    def test_inline_cd_img_click_routes_through_local_preview(self):
        self.assertIn('hsOpenLocalPreviewHref(src, im)', CORE)
        self.assertIn('hsOpenFile(path, "", im)', CORE)

    def test_markdown_line_routes_and_protocols(self):
        self.run_js(r'''
for (const [href, path, line] of [
  ['README.md:12', 'README.md', '12'], ['README.md:12-20', 'README.md', '12'],
  ['app.ts:7', 'app.ts', '7'], ['app.py:42:8', 'app.py', '42'],
  ['docs/a.md:12', 'docs/a.md', '12'], ['./a.md#L5', 'a.md', '5'],
  ['./a.md#L5-L9', 'a.md', '5'],
  ['docs/a%20b.md#L8', 'docs/a b.md', '8'],
  ['file:///Users/a/frontend/style.css#L7521-L7540', '/Users/a/frontend/style.css', '7521'],
  ['file:///Users/a/frontend/style.css#L7521-7540', '/Users/a/frontend/style.css', '7521'],
  ['file:///Users/a/my%20notes.md#L10', '/Users/a/my notes.md', '10'],
  ['file://localhost/Users/a/app.py:42', '/Users/a/app.py', '42'],
  ['file://localhost/Users/a/app.py:42-50', '/Users/a/app.py', '42'],
  ['file:///C:/Users/a/notes.md#L3-L8', 'C:/Users/a/notes.md', '3'],
  ['file:///Users/a/README.md#intro', '/Users/a/README.md', ''],
]) {
  const {a, ev} = click(href);
  assert.deepEqual(opened.pop(), {path, line, source: a});
  assert.equal(ev.prevented, true); assert.equal(ev.stopped, true);
}
for (const href of ['javascript:void(0)', 'vscode://file/x', 'file://evil.example/share/a.md', 'custom.app:12', 'README.md:invalid']) {
  const {ev} = click(href);
  assert.equal(ev.prevented, true); assert.equal(ev.stopped, false);
}
assert.equal(click('#section').ev.prevented, false);
click('https://example.com/a.md:12'); click('mailto:user@example.com'); click('tel:123');
assert.deepEqual(pages, ['https://example.com/a.md:12']);
assert.deepEqual(external, ['mailto:user@example.com', 'tel:123']);
assert.equal(opened.length, 0);
''')

    def test_markdown_renderer_allows_local_file_urls_only(self):
        patch_start = CORE.index("const LOCAL_FILE_URL_RE =")
        patch_end = CORE.index("mdWithLocalFileLinks(md);", patch_start)
        patch_src = CORE[patch_start:patch_end]
        md_lib = os.path.join(ROOT, "frontend", "vendor", "markdown-it.min.js")
        script = f'''
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const ctx = {{}};
ctx.window = ctx; ctx.self = ctx; ctx.globalThis = ctx;
vm.createContext(ctx);
vm.runInContext(fs.readFileSync({json.dumps(md_lib)}, 'utf8'), ctx);
vm.runInContext({json.dumps(patch_src)}, ctx);
const md = ctx.mdWithLocalFileLinks((ctx.window.markdownit || ctx.markdownit)({{ html: false, linkify: true, breaks: false }}));
const ok = md.render('[style.css](file:///Users/a/frontend/style.css#L7521-L7540) [notes.md](file://localhost/tmp/a%20b.md#L10)');
assert.ok(ok.includes('<a href="file:///Users/a/frontend/style.css#L7521-L7540">style.css</a>'), ok);
assert.ok(ok.includes('<a href="file://localhost/tmp/a%20b.md#L10">notes.md</a>'), ok);
for (const bad of ['file://evil.example/share/x.md', 'javascript:alert(1)', 'vbscript:msgbox(1)', 'data:text/html,hi']) {{
  const out = md.render('[bad](' + bad + ')');
  assert.ok(!out.includes('<a '), bad + ' should not render as link: ' + out);
}}
'''
        result = subprocess.run(["node"], input=script, capture_output=True, text=True, encoding="utf-8", timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)


class RelativeFileLinkContext(unittest.TestCase):
    def test_markdown_link_passes_its_originating_anchor(self):
        self.assertIn("hsOpenFileHref(href, a)", CORE)
        self.assertIn("function hsOpenFileHref(href, source)", CHAT)
        self.assertIn("hsOpenFile(path, line, source)", CHAT)

    def test_bare_and_code_paths_keep_the_same_context(self):
        self.assertIn('hsOpenFile(m[1], m[2] || m[3] || "", c)', CHAT)
        self.assertIn("hsOpenFile(path, line, a)", CHAT)

    def test_context_root_comes_from_the_owning_session(self):
        fn = re.search(r"function hsFileContextRoot\(source\) \{[\s\S]+?\n\}", CHAT)
        self.assertTrue(fn, "缺少会话文件根解析")
        body = fn.group(0)
        self.assertIn('source.closest(".hs-page")', body)
        self.assertIn("x.el === page", body)
        self.assertIn("x.resume_id, x.session_id", body)
        self.assertIn('return "abs:" + cwd', body)
        self.assertIn("view.draftDomain", body)
        self.assertIn("fileCwd: (buildOpts && buildOpts.cwd)", CHAT)

    def test_cwd_is_tried_before_registered_repositories(self):
        fn = re.search(r"async function hsResolveFile\(path, source\) \{[\s\S]+?\n\}", CHAT)
        self.assertTrue(fn, "缺少文件解析函数")
        body = fn.group(0)
        self.assertLess(body.index("hsFileContextRoot(source)"), body.index('api("/workbench/domains")'))
        self.assertIn("rootKey = contextRoot", body)
        self.assertIn("_hsRootHit.set(rootKey, c)", body)

    def test_encoded_local_path_is_decoded_once(self):
        self.assertIn("path = decodeURI(path)", CHAT)


if __name__ == "__main__":
    unittest.main()

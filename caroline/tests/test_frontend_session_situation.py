"""会话页右侧信息卡的静态契约。"""
import re
import os
import unittest

import _srcmap


ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
CHAT = _srcmap.chat_src()
CSS = open(os.path.join(ROOT, "frontend", "style.css"), encoding="utf-8").read()
UI = _srcmap.ui_server_src()
RECAP = open(os.path.join(ROOT, "caroline", "lib", "engine_adapters", "recap.py"),
             encoding="utf-8").read()


class SessionSituationCard(unittest.TestCase):
    def test_只有可折叠分区显示箭头且无总标题(self):
        self.assertIn('class="hs-sit"', CHAT)
        for title in (">任务<", ">项目<", ">最近制品<", ">回顾<", ">变更<", ">项目与记录<"):
            self.assertIn(title, CHAT)
        # 保留「项目与记录」局部分组，但不新增占空间的侧栏总标题。
        self.assertNotIn('hs-sit-context-label', CHAT)
        self.assertNotIn("<h2>会话信息</h2>", CHAT)
        block = CHAT[CHAT.index("function hsSituationMarkup"):CHAT.index("function hsSituationAgo")]
        # 箭头只属于能折叠的分区：待审批、任务、制品与记忆。
        # 项目、回顾、变更三区不折叠,也就不该有箭头——有箭头意味着可以按。
        rest = block[block.index("hs-sit-projects"):block.index("hs-sit-memory")] \
            + block[block.index("hs-sit-recap"):block.index("hs-sit-approvals")]
        self.assertNotIn("chev", rest)
        self.assertNotIn("svg", rest)
        self.assertEqual(block.count("appr-chev"), 5)

    def test_项目默认三条且可展开收起(self):
        self.assertIn("HS_SIT_PROJECT_LIMIT = 3", CHAT)
        self.assertIn("'sit.moreProjects'", CHAT)
        self.assertIn("projects.classList.toggle('open')", CHAT)

    def test_项目和制品名称前有装饰图标(self):
        self.assertIn('class="hs-sit-icon" aria-hidden="true"', CHAT)
        self.assertIn('HS_SIT_FOLDER_ICON = \'<span class="ico-folder-open" aria-hidden="true"></span>\'', CHAT)
        self.assertNotIn('file-browser-folder-closed-original-34d18b546b71.png', CHAT)
        for name in ('project', 'artifact'):
            self.assertIn('class="hs-sit-' + name + '-name"', CHAT)
            self.assertIn('.hs-sit-' + name + '-name {', CSS)
            self.assertNotIn('.hs-sit-' + name + ' > span:first-child', CSS)
        self.assertIn('function hsSituationArtifactIcon(item)', CHAT)
        for icon in ('note', 'image', 'code', 'browser', 'braces', 'link', 'file'):
            self.assertIn('return ICONS.' + icon, CHAT)
        self.assertIn('flex: 0 0 14px; width: 14px; height: 14px', CSS)
        self.assertIn('.hs-sit-icon > .ico-folder-open { display: block; width: 12px; height: 12px;', CSS)
        self.assertNotIn('hs-sit-artifact-kind', CHAT)
        self.assertNotIn('hs-sit-artifact-kind', CSS)

    def test_项目可从卡片添加(self):
        self.assertIn('class="hs-sit-project-add"', CHAT)
        self.assertIn("await _wfRepoPick(null, domain)", CHAT)
        self.assertIn("await hsSituationSync(v)", CHAT)

    def test_项目点击后在侧栏IDE打开(self):
        self.assertIn("function hsSituationOpenProject(project)", CHAT)
        self.assertIn("openFilesPage({ id, name }, false)", CHAT)
        self.assertIn("showAppSide(page)", CHAT)
        self.assertIn('data-project-index="', CHAT)

    def test_变更开既有审阅侧栏(self):
        self.assertNotIn("hs-sit-modal-card", CHAT)
        self.assertIn("hsRvOpen(v, row._turn, '')", CHAT)
        self.assertIn("row._turn._rvOpts = { title: '会话变更', session: true }", CHAT)

    def test_记忆在变更下方只读展示项目模型(self):
        block = CHAT[CHAT.index('function hsSituationMarkup'):CHAT.index('const HS_SIT_ARTIFACT_FOLD_KEY')]
        self.assertLess(block.index('hs-sit-changes'), block.index('hs-sit-memory'))
        self.assertIn('class="hs-sit-memory-body md"', block)
        self.assertIn("'/workbench/project-memory?domain='", CHAT)
        self.assertIn("'/workbench/memory?name='", CHAT)
        self.assertIn('projectMemoryBodyHtml(text, true)', CHAT)
        self.assertIn("'sit.noMemoryOverview'", CHAT)
        self.assertIn('openWorkflowMemory({ id: domain })', CHAT)
        self.assertIn('60000', CHAT)
        self.assertIn('!hsSituationVisible(v)', CHAT)
        self.assertIn('gen === v.situationMemoryGen', CHAT)
        for gone in ("'/workbench/memory/edit'", 'hs-sit-private'):
            self.assertNotIn(gone, CHAT)
        self.assertNotIn('contenteditable', block)
        self.assertIn('.hs-sit-memory-body', CSS)

    def test_无变更也统一显示零增删(self):
        self.assertIn('<span class="hs-cadd">+0</span><span class="hs-cdel">-0</span>', CHAT)
        self.assertNotIn("stat.innerHTML = files.length", CHAT)
        self.assertIn("font-size: 11.5px", CSS)

    def test_recap_截断时悬停显示全文(self):
        self.assertIn("function hsSituationTipBind(el, text, truncatedOnly = false)", CHAT)
        self.assertIn("function hsSituationTruncatedTitle(el, text)", CHAT)
        self.assertIn("el.scrollHeight > el.clientHeight + 1", CHAT)
        self.assertNotIn("el.title = full", CHAT)
        self.assertIn("el.setAttribute('aria-label', full)", CHAT)
        self.assertIn("hsSituationTipShow(el, full)", CHAT)
        self.assertIn("className = 'hs-sit-tooltip'", CHAT)
        self.assertIn("const useAbove =", CHAT)
        self.assertIn(".hs-sit-tooltip {", CSS)
        self.assertIn("_hsSituationTip.style.width = 'max-content'", CHAT)
        self.assertIn("max-width: min(360px, calc(100vw - 24px))", CSS)
        self.assertNotIn("_hsSituationTip.style.width = Math.min(360", CHAT)
        self.assertIn("border-radius: 12px", CSS)
        self.assertIn("hsSituationTruncatedTitle(recapEl, recapText)", CHAT)

    def test_信息卡操作提示与回顾复用同一浮层(self):
        self.assertNotIn('title="在 IDE 中打开"', CHAT)
        self.assertNotIn('title="添加项目"', CHAT)
        self.assertIn("hsSituationTipBind(row, DeskI18n.t('sit.openInIde'))", CHAT)
        self.assertIn("hsSituationTipBind(projectAdd, DeskI18n.t('sit.addProject'))", CHAT)
        # 制品行的提示是它自己的说明或路径:标题被截断时这一句就是全文
        self.assertIn("hsSituationTipBind(row, item && item.note ? item.note : "
                      "(item ? item.ref : ''))", CHAT)

    def test_边框与分隔均为一像素(self):
        self.assertIn("--hs-sit-line: 1px", CSS)
        self.assertIn("--hs-sit-line: .5px", CSS)  # Retina 上一枚物理像素
        # 悬浮卡片四边同一条描边。
        self.assertIn("border: var(--edge-w) solid var(--edge-line); border-radius: 12px", CSS)
        self.assertIn("border-bottom: var(--hs-sit-line) solid var(--border-weak-base)", CSS)
        self.assertIn("left: 18px; right: 18px; bottom: 0", CSS)

    def test_信息栏以圆角卡片浮在会话之上(self):
        self.assertIn("container-name: hs-chat", CSS)
        self.assertIn(".overlay-content.hs-page { position: relative; --hs-sit-w: 320px; }", CSS)
        sidebar = CSS.split('.hs-sit {', 1)[1].split('}', 1)[0]
        self.assertIn("--hs-sit-gap: 8px", sidebar)
        self.assertIn("top: var(--hs-sit-gap); right: var(--hs-sit-gap); "
                      "bottom: max(var(--hs-sit-gap), env(safe-area-inset-bottom))", sidebar)
        self.assertIn("width: min(var(--hs-sit-w), 82%)", sidebar)
        self.assertNotIn("--edge-rail", sidebar)
        dock = CSS[CSS.index("/* 只有页头按钮能打开信息栏。"):]
        dock = dock[:dock.index("@media (hover: none) and (pointer: coarse)")]
        # 宽窄窗口都保持悬浮卡片，不挤压正文。
        self.assertNotIn("@container hs-chat (min-width: 1001px)", CSS)
        self.assertNotIn("@container hs-chat (max-width: 1000px)", CSS)
        self.assertNotIn("--hs-sit-dock", CSS)
        self.assertIn(".hs-page.hs-sit-open:not(.rv-on):not(.lr-on) .hs-sit { display: block; }", dock)
        self.assertNotIn("margin-right: var(--hs-sit-w)", CSS)
        self.assertIn("position: absolute; z-index: 10;", sidebar)
        # 卡片不随程序坞平移；正文也不再按卡片预留固定右距。
        self.assertNotIn("body.dock-open .hs-sit", CSS)
        self.assertNotIn("--hs-pad-r: 444px", CSS)
        self.assertNotIn("@container hs-chat (max-width: 1260px)", CSS)

    def test_深色信息栏按截图配色_浏览器空标签仍用面板底色(self):
        """2026-12-30 用户给出截图,深色信息栏的底色、分隔线、标题和次要文字按图取色。"""
        self.assertIn("--app-pane-bg: var(--ink-9)", CSS)
        sidebar = CSS[CSS.index(".hs-sit {"):CSS.index(".hs-sit-sec {")]
        browser = re.search(r"\.br-view \{([^}]+)\}", CSS).group(1)
        self.assertIn("background: var(--ink-10);", sidebar)
        dark = re.search(r'html:not\(\[data-theme="light"\]\) \.hs-sit \{([^}]+)\}', sidebar).group(1)
        for rule in ("background: #1f1f1f;", "--border-weak-base: #2a2a2a;", "--hs-sit-line: 1px;", "--hs-sit-title: #efefef;",
                     "--ink-42: #9e9e9e;", "--ink-35: #9e9e9e;"):
            self.assertIn(rule, dark)
        self.assertIn("color: var(--hs-sit-title, var(--ink-71));", CSS)
        self.assertIn(".hs-page .hs-box { --hs-box-bg: var(--ink-16);", CSS)
        self.assertIn("background: var(--app-pane-bg)", browser)

    def test_侧栏打开后正文列不再按黄金分割偏移(self):
        self.assertNotIn("--hs-col-ml: calc(61.8% - 454.8px)", CSS)
        self.assertNotIn("@container hs-chat (min-width: 1261px)", CSS)

    def test_信息栏只由按钮开合且默认收起(self):
        self.assertNotIn("if (!hsSituationEnabled()) return ''", CHAT)
        # 信息栏由页头按钮开合，窄版面也不另加遮罩。
        self.assertNotIn("hs-sit-close", CHAT)
        self.assertNotIn("hs-sit-top", CHAT)
        self.assertNotIn("hs-sit-top", CSS)
        self.assertIn("function hsSituationToggleActive()", CHAT)
        self.assertIn("function hsSituationCornerState()", CHAT)
        self.assertIn("(hover: none) and (pointer: coarse)", CHAT)
        self.assertIn("navigator.maxTouchPoints", CHAT)
        self.assertIn('classList.toggle("hs-sit-compact", hsSituationCompact(el))', CHAT)
        # 默认收起，所有尺寸下都没有自动显示的规则。
        self.assertIn("display: none; position: absolute", CSS)
        self.assertNotIn("--hs-sit-inline", CSS)
        self.assertNotIn("--hs-sit-inline", CHAT)
        self.assertIn("localStorage.getItem(HS_SIT_OPEN_KEY) === '1'", CHAT)
        self.assertIn("el.classList.toggle('hs-sit-open', hsSituationPrefOpen())", CHAT)
        mobile = CSS[CSS.index("@media (hover: none) and (pointer: coarse)") :]
        self.assertNotIn(".hs-sit { display: none !important; }", mobile)
        self.assertIn(".hs-page:not(.rv-on) .hs-composer { --hs-pad-r: var(--hs-mobile-pad-r, 18px)", mobile)
        self.assertIn(".hs-page.hs-touch-gutters:not(.rv-on) .hs-composer {", CSS)
        self.assertNotIn(".hs-page.hs-sit-compact:not(.rv-on) .hs-composer {", CSS)
        self.assertIn('classList.toggle("hs-touch-gutters", hsSituationTouchFallback())', CHAT)
        self.assertEqual(CSS.count("--hs-pad-r: var(--hs-mobile-pad-r, 18px)"), 2)

    def test_收起时不取信息(self):
        self.assertIn("if (!force && !hsSituationVisible(v)) return;", CHAT)
        self.assertIn("if (open) hsSituationSync(v, true);", CHAT)

    def test_信息栏不跟随其他右栏的铺满断点(self):
        self.assertNotIn("hs-sit-disabled", CHAT)
        self.assertNotIn("hs-sit-scrim", CHAT)
        self.assertNotIn("hs-sit-full", CHAT + CSS)
        self.assertIn("hsSituationSetPrefOpen(open);", CHAT)
        self.assertIn("width < DESK_SIDE_SPLIT_MIN", CHAT)
        self.assertIn(".hs-page.hs-sit-compact:is(.rv-on, .lr-on) >", CSS)

    def test_旧后端期间项目走现有接口回退(self):
        """前端资源可热更新,后端接口要等进程重启。跨版本那一小段里卡片不能整块失效。
        记忆那一路随卡片一起撤了,制品另有自己的接口(见 test_frontend_situation_artifacts)。"""
        self.assertIn("const sessions = await api('/session'", CHAT)
        self.assertIn("'/repos'", CHAT)
        self.assertIn("data = { domain: workspace, projects, recap: null }", CHAT)

    def test_会话接口按作用域返回数据(self):
        self.assertIn('seg[3] == "situation"', UI)
        self.assertIn("_repo_items(workspace)", UI)
        self.assertNotIn("_git_branch_for_cwd", UI)   # 2026-12-30 用户要求项目行不显示分支,不必再读 Git
        self.assertIn("_artifacts.list_items(workspace)", UI)
        self.assertIn('(ad.index.get(sid) or {}).get("recap")', UI)

    def test_recap_保存到当前会话索引(self):
        self.assertIn('row["recap"] = {"text": text', RECAP)
        self.assertIn("self._save_index()", RECAP)


if __name__ == "__main__":
    unittest.main()

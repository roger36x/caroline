"""子代理这一层的头:标题与正文左对齐,右侧那枚钮说清楚它只是收起、不停子代理。

对齐:头内层(.hs-agv-hin)与正文各块本来就都收在 --hs-col 这一列里,两者的左缘实测
都是 544。错位来自列内的第一个 flex 项——状态点排在标题前面,把标题推到了 560,
比正文右 16px(2026-08-24 用户实见)。点是这一行的标记不是内容,用负 margin 挂到列外的
空白里(量 = 点宽 6px + 行 gap 10px),标题就落回 544。用负 margin 不用绝对定位,
是为了保住 flex 那套垂直居中。

那枚钮:hsAgentClose 里没有任何停止调用(清轮询、摘掉浮层、重算入口就完了),子代理
继续在后台跑。原来画的是一个 ×,读起来像「终止」——同一个位置在提问面板与审阅侧栏
确实是关掉一件事,这里却不是。现在保留「主线」文字,方向提示用图标而不是文字箭头。
"""
import os
import re
import unittest

import pytest

import _srcmap
from frontend_context_webkit import pytestmark as _native_webkit, webkit  # noqa: F401

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
JS = _srcmap.chat_src()
CSS = open(os.path.join(ROOT, "frontend", "style.css"), encoding="utf-8").read()
CLOSE = re.search(r"function hsAgentClose\(v\)[\s\S]+?\n}", JS).group(0)


class 标题与正文同一列(unittest.TestCase):
    def test_状态点挂到列外(self):
        m = re.search(r"\n\.hs-page \.hs-agv-h \.rp-dot \{[^}]*\}", CSS)
        self.assertTrue(m, "找不到头里状态点的规则")
        self.assertIn("margin-left: -16px", m.group(0))

    def test_负margin的量对得上点宽加gap(self):
        """点宽 6px(.rp-dot)+ 行 gap 10px(.hs-agv-hin)= 16px。任一处改了这里要跟着改。"""
        dot = re.findall(r"\n\.rp-dot \{[^}]*\}", CSS)[-1]
        self.assertIn("width: 6px", dot)
        hin = re.search(r"\n\.hs-page \.hs-agv-hin \{[^}]*\}", CSS).group(0)
        self.assertIn("gap: 10px", hin)

    def test_头与正文取同一个列宽token(self):
        hin = re.search(r"\n\.hs-page \.hs-agv-hin \{[^}]*\}", CSS).group(0)
        self.assertIn("max-width: var(--hs-col)", hin)
        body = re.search(r"\.hs-page \.hs-agv-turn \{[^}]*\}", CSS).group(0)
        self.assertIn("max-width: var(--hs-col)", body)


class 返回钮的语义(unittest.TestCase):
    def test_关闭不停子代理(self):
        """判据落在实现上:这个函数里不该出现任何停止/中断类的调用。"""
        for bad in ("api(", "stop", "abort", "kill", "DELETE"):
            self.assertNotIn(bad, CLOSE, "hsAgentClose 里不该有 %s" % bad)

    def test_钮上写明是返回主线(self):
        m = re.search(r'<button class="hs-agv-x"[^>]*>[\s\S]{0,200}?</button>', JS)
        self.assertTrue(m, "找不到那枚钮的模板")
        self.assertIn('DeskI18n.t("agent.backToMain")', m.group(0))
        self.assertIn('class="ui-arrow-icon is-left"', m.group(0))
        self.assertIn('hsEsc(DeskI18n.t("ctx.main"))', m.group(0))
        self.assertNotIn('←', m.group(0))

    def test_不再是一个叉(self):
        """× 在别处(提问面板/审阅侧栏)是「关掉一件事」,这里语义不同,不该共用同一个形。"""
        m = re.search(r'<button class="hs-agv-x"[^>]*>[\s\S]{0,200}?</button>', JS).group(0)
        self.assertNotIn("qclose", m)

    def test_不弹悬浮提示但保留读屏名称(self):
        """按钮已写「主线」，悬停提示属重复信息，2026-12-15 统一清理时删去。"""
        m = re.search(r'<button class="hs-agv-x"([^>]*)>', JS).group(1)
        self.assertNotIn("title=", m)
        self.assertIn("aria-label=", m)

    def test_切换菜单里那条主线用同一个函数(self):
        """两处都是「回主线」,不该一处收起一处另做一套。"""
        pick = re.search(r"function hsAgentPick\(v, anchor\)[\s\S]+?\n}", JS).group(0)
        self.assertIn('label: DeskI18n.t("ctx.main")', pick)
        self.assertIn("hsAgentClose(v)", pick)


@pytest.mark.desktop
@_native_webkit
def test_native_webkit_phone_agent_title_keeps_status_and_back_button_visible(webkit):
    webkit('''<main class="overlay-content hs-page" style="width:100%"><div class="hs-wrap">
      <div class="hs-body"><div class="hs-stream hs-col">正文</div></div>
      <div class="hs-agview"><div class="hs-agv-h"><div class="hs-agv-hin">
        <i class="rp-dot rp-dot-run"></i>
        <span class="hs-agv-t">集中盘点手机工作台与内置应用的字号和界面布局规则</span>
        <span class="hs-agv-st">运行中 · 19 秒前</span>
        <button class="hs-agv-x"><span class="ui-arrow-icon is-left" aria-hidden="true"></span><span>主线</span></button>
      </div></div></div>
    </div></main>''', '''
async function run() {
  const css = document.querySelector('style').textContent;
  const markup = document.querySelector('.hs-page').outerHTML;
  for (const [w, h, coarse, platform, size] of [
    [320, 640, true, '', '16.5px'], [390, 844, true, '', '16.5px'],
    [860, 400, true, '', '16.5px'], [390, 844, false, '', '14px'],
    [860, 400, false, '', '14px'], [390, 844, true, 'os-windows', '14px']
  ]) {
    const frame = document.createElement('iframe');
    frame.style.cssText = `position:fixed;left:0;top:0;width:${w}px;height:${h}px;border:0;`;
    document.body.appendChild(frame);
    const d = frame.contentDocument;
    d.open();
    d.write('<!doctype html><html class="' + platform + '"><head><meta charset="utf-8"><style>' +
      (coarse ? css.replaceAll('(pointer: coarse)', '(min-width: 0px)') : css) +
      '</style></head><body>' + markup + '</body></html>');
    d.close();
    await new Promise(r => setTimeout(r, 20));
    if (frame.contentWindow.innerWidth !== w) throw Error(`unready ${w}px fixture`);
    const [head, title, status, back] = ['.hs-agv-hin', '.hs-agv-t', '.hs-agv-st', '.hs-agv-x']
      .map(sel => d.querySelector(sel));
    const style = el => frame.contentWindow.getComputedStyle(el);
    const rect = el => el.getBoundingClientRect();
    if (style(title).fontSize !== size) throw Error(`title ${w}/${h}/${platform}: ${style(title).fontSize}`);
    if (style(status).fontSize !== '12.5px' || style(back).fontSize !== '12.5px')
      throw Error('changed secondary type');
    if (size === '16.5px') {
      if (Math.abs(rect(title).left - rect(head).left) > 0.5 || rect(back).right > rect(head).right + 0.5)
        throw Error(`header alignment at ${w}: title ${rect(title).left}, back ${rect(back).right}, head ${rect(head).left}–${rect(head).right}`);
      if (rect(status).width < 3 * 12.5 || rect(status).right > rect(back).left + 0.5)
        throw Error(`long title hides status or back button at ${w}: status width ${rect(status).width}`);
      if (w <= 390 && (style(title).textOverflow !== 'ellipsis' || title.scrollWidth <= title.clientWidth))
        throw Error('long title is not truncated');
    }
    frame.remove();
  }
}
''')


if __name__ == "__main__":
    unittest.main()

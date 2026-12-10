"""聊天无常驻上下文栏；跨会话问询与引擎异常仍可见。"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import unittest

import pytest
from frontend_context_webkit import function, webkit

ROOT = Path(__file__).resolve().parents[2]
PAGE = (ROOT / "frontend/app-chat-page.js").read_text(encoding="utf-8")
CSS = (ROOT / "frontend/style.css").read_text(encoding="utf-8")


class 模板顺序(unittest.TestCase):
    def test_跨会话行没有右侧说明(self):
        self.assertNotIn("hs-peer-note", PAGE + CSS)
        self.assertNotIn("后台处理，不影响当前会话", PAGE)

    def test_常驻栏隐藏且不屏蔽独立引擎提示(self):
        self.assertIn('class="hs-context hs-col" hidden', PAGE)
        self.assertIn('.hs-context[hidden] { display: none; }', CSS)
        self.assertNotIn('.hs-context + .hs-env { display: none', CSS)
        self.assertLess(PAGE.index('class="hs-peer hs-col"'), PAGE.index('class="hs-box hs-col"'))

    def test_来源与阶段分别展示(self):
        self.assertIn('<span class="hs-peer-main"></span><span class="hs-peer-phase"></span>', PAGE)

    def test_关闭按钮继承提示字号与行高(self):
        rule = CSS.split('.hs-page .hs-env-x {', 1)[1].split('}', 1)[0]
        self.assertIn('font-size: inherit;', rule)
        self.assertIn('line-height: inherit;', rule)
        self.assertIn('margin-top: calc((1lh - 18px) / 2)', rule)
        self.assertIn('align-self: flex-start;', rule)


def composer_markup():
    # 直接取生产模板，避免夹具继续沿用旧版 DOM 顺序。
    start = PAGE.index("'<div class=\"hs-composer\">'")
    end = PAGE.index("'<div class=\"hs-box hs-col\">'", start)
    template = PAGE[start:end] + "'<div class=\"hs-box hs-col\">'"
    composer = subprocess.check_output([
        'node', '-e', 'const HS_ICONS={chev:"<svg></svg>"};console.log(' + template + ')'
    ], text=True)
    return composer + '<div class="hs-inp">合成草稿</div><div class="hs-row"></div></div></div>'


@pytest.mark.skipif(sys.platform != "darwin" or not shutil.which("swiftc")
                    or os.environ.get("DESK_WEBKIT_TESTS") != "1", reason="需启用 WebKit 验收")
@pytest.mark.desktop
def test_webkit无常驻栏且长来源不遮住状态(tmp_path):
    composer = composer_markup()
    script = '''
      const rect = el => el.getBoundingClientRect();
      window.collectComposerLayout = () => {
        const results = [];
        const page = document.querySelector('.hs-page');
        const peer = document.querySelector('.hs-peer');
        const rail = document.querySelector('.hs-context');
        const box = document.querySelector('.hs-box');
        const main = document.querySelector('.hs-peer-main');
        const phase = document.querySelector('.hs-peer-phase');
        const env = document.querySelector('.hs-env');
        const title = document.querySelector('.hs-env-t');
        main.textContent = 'desktop · Caroline 迭代 · Shepherd · Shepherd 会话注入架构盘点 · 很长的来源标题';
        title.textContent = '旧待发消息恢复未完成';
        for (const width of [320, 390, 1000]) {
          page.style.width = width + 'px';
          for (const theme of ['dark', 'light']) {
            document.documentElement.dataset.theme = theme;
            for (const state of ['等待处理', '正在处理']) {
              phase.textContent = state;
              peer.hidden = false;
              const composer = document.querySelector('.hs-composer');
              const heightWithPeer = rect(composer).height;
              results.push({width, theme, state,
                peerHeight: rect(peer).height,
                peerFits: peer.scrollWidth <= peer.clientWidth,
                peerAbove: rect(peer).bottom <= rect(box).top,
                railHidden: rect(rail).height === 0 && getComputedStyle(rail).display === 'none',
                sourceClipped: main.scrollWidth > main.clientWidth,
                phaseVisible: phase.scrollWidth <= phase.clientWidth && rect(phase).right <= rect(peer).right,
                phaseAdjacent: Math.abs(rect(phase).left - rect(main).right - 7) <= 1,
                rowsInside: [peer,box].every(el => rect(el).left >= 0 && rect(el).right <= width),
                idleNoticeHidden: rect(env).height === 0 && getComputedStyle(env).display === 'none',
              });
              peer.hidden = true;
              const last = results[results.length - 1];
              last.hiddenCollapses = rect(peer).height === 0 && rect(composer).height < heightWithPeer;
              env.hidden = false;
              env.classList.add('on', 'error');
              last.activeNoticeVisible = rect(env).height > 0 && rect(env).bottom <= rect(box).top;
              env.hidden = true;
            }
          }
        }
        window.webkit.messageHandlers.result.postMessage({results});
      };
    '''
    html = '''<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><style>%s</style>
      <div class="overlay-content hs-page" style="height:844px;position:relative"><div class="hs-body"></div>%s</div>
      <script>%s</script>''' % (CSS, composer, script)
    page = tmp_path / "composer-status.html"
    page.write_text(html, encoding="utf-8")
    binary = tmp_path / "composer-status"
    fixture = Path(__file__).parent / "fixtures/composer_status_webkit.swift"
    subprocess.run(["swiftc", str(fixture), "-o", str(binary)], capture_output=True, text=True,
                   check=True, timeout=90)
    result = subprocess.run([str(binary), str(page)], capture_output=True, text=True, timeout=50)
    assert result.returncode == 0, result.stderr
    data = json.loads(result.stdout)
    assert "error" not in data, data
    assert len(data["results"]) == 12, data
    for layout in data["results"]:
        assert layout['peerHeight'] <= 26, layout
        for key in ('peerFits', 'peerAbove', 'railHidden', 'phaseVisible', 'phaseAdjacent', 'rowsInside',
                    'idleNoticeHidden', 'hiddenCollapses', 'activeNoticeVisible'):
            assert layout[key], (key, json.dumps(layout, ensure_ascii=False))
        if layout['width'] < 400:
            assert layout['sourceClipped'], layout


@pytest.mark.skipif(sys.platform != 'darwin' or not shutil.which('swiftc')
                    or os.environ.get('DESK_WEBKIT_TESTS') != '1', reason='需启用 WebKit 验收')
@pytest.mark.desktop
@pytest.mark.parametrize('theme,width,locale', [('dark', 320, 'zh'), ('light', 320, 'en'),
                                                 ('dark', 1100, 'en'), ('light', 1100, 'zh')])
def test_notice_presentation_and_review_gate(webkit, theme, width, locale):
    script = '\n'.join(function('app-chat-core.js', name) for name in (
        'hsEnvironment', 'hsEnvironmentRelevant', 'hsEnvironmentBegin', 'hsEnvironmentReadyDuration',
        'hsEnvironmentHide', 'hsEnvFull', 'hsEnvironmentToggle', 'hsDeliveryBlocked')) + r'''
const HS_MODEL_PROGRESS = new Set();
const calls = [];
function hsLoginShell(){calls.push('login');}
function hsShepherdReconcile(v,id){calls.push(id);}
function hsDeliveryAcceptUnknown(v,id){calls.push(id);}
function hsQIssue(){} function hsBusy(){} function hsContextStatusSync(){}
const assert=(value,message)=>{if(!value)throw Error(message);};
function run(){
 const q=s=>document.querySelector(s), el=q('.hs-env');
 const v={envEl:el,engine:'pi',sid:'fixture'};
 const shown=node=>node.getBoundingClientRect().width>0;
 const review=q('.hs-env-chev'), action=q('.hs-env-a'), close=q('.hs-env-x'), detail=q('.hs-env-d');
 q('.hs-env-bar').onclick=()=>hsEnvironmentToggle(v);
 assert(!shown(el),'idle notice does not reserve space');
 hsEnvironment(v,{state:'ready',stage:'draft',label:DeskI18n.t('notice.draftRestored')});
 assert(shown(el)&&!shown(action)&&!shown(review)&&!shown(close),'draft is just one line');
 assert(getComputedStyle(el).backgroundColor==='rgba(0, 0, 0, 0)','draft is not a card');
 hsEnvironment(v,{state:'error',stage:'turn',label:'Engine timed out',details:['Engine timed out']});
 assert(shown(close)&&!shown(review)&&!shown(action),'plain error does not offer duplicate details or retry');
 hsEnvironment(v,{state:'error',stage:'auth',label:'Account expired',action:{kind:'terminal',label:'Login'}});
 assert(q('.hs-env-t').textContent===DeskI18n.t('notice.loginRequired'),'login states what is needed');
 assert(shown(action)&&!shown(close)&&action.textContent===DeskI18n.t('notice.signIn'),'login action is direct');
 action.click();assert(calls.join()==='login','existing sign-in handler');
 hsDeliveryBlocked(v,{status:'terminal_unknown',request_id:'req-fixture'});
 assert(q('.hs-env-t').textContent===DeskI18n.t('notice.deliveryUnconfirmed'),'unknown delivery is not failure');
 assert(review.textContent===DeskI18n.t('notice.viewStatus')&&!shown(action)&&!shown(close),'review is the only entry');
 action.click();assert(calls.length===1,'confirmation handler inaccessible before review');
 review.click();assert(shown(action)&&shown(detail)&&calls.length===1,'opening details does not continue or retry');
 action.click();assert(calls.join()==='login,req-fixture','explicit action reaches original confirmation handler');
 hsEnvironment(v,{state:'warning',stage:'recovery',label:'Previous turn could not be verified',
   details:['Original record stays available. The turn will not be rerun.'],
   action:{kind:'shepherd-reconcile',label:'Continue',attemptID:'attempt-fixture'}});
 assert(!shown(action)&&!shown(detail)&&review.getAttribute('aria-expanded')==='false','a new block starts folded');
 assert(review.textContent===DeskI18n.t('notice.viewRecovery'),'recovery review is distinct from delivery');
 review.click();assert(shown(detail)&&shown(action)&&calls.length===2,'recovery review is read-only');
 for (const node of [review,action,q('.hs-env-t'),detail]) {
  const r=node.getBoundingClientRect(), bounds=el.getBoundingClientRect();
  assert(r.left>=bounds.left&&r.right<=bounds.right,'notice contents fit the viewport');
 }
 action.click();assert(calls.join()==='login,req-fixture,attempt-fixture','explicit recovery reaches existing handler');
 assert(q('.hs-inp').textContent==='合成草稿','notice handling does not change the draft');
 hsEnvironmentHide(v,true);assert(!shown(el),'hide releases space');
}
'''
    script = f'DeskI18n.setLocale({json.dumps(locale)});\n' + script
    webkit('<main class="hs-page overlay-content" style="height:844px">'
           + composer_markup() + '</main>', script, width, 844, theme)


@pytest.mark.skipif(sys.platform != 'darwin' or not shutil.which('swiftc')
                    or os.environ.get('DESK_WEBKIT_TESTS') != '1', reason='需启用 WebKit 验收')
@pytest.mark.desktop
@pytest.mark.parametrize('theme,width', [('dark', 390), ('light', 390),
                                         ('dark', 1100), ('light', 1100)])
def test_notice_close_aligns_with_first_text_line(webkit, theme, width):
    script = r'''
function run(){
 const q=s=>document.querySelector(s), env=q('.hs-env'), title=q('.hs-env-t');
 const close=q('.hs-env-x'), action=q('.hs-env-a');
 env.hidden=false;
 for(const os of ['', 'os-windows']){
  document.documentElement.className=os;
  for(const fontSize of [13, 15]){
   env.style.fontSize=fontSize+'px';
   for(const state of ['error', 'warning', 'update']){
    for(const multiline of [false,true]){
     env.className='hs-env hs-col on '+state+(multiline?' open':'');
     title.textContent=multiline?'连接异常，需要检查网络后再继续。'.repeat(12):'连接异常（诊断 frame-output）';
     for(const withAction of [false,true]){
      action.hidden=!withAction; action.textContent='查看';
      const t=title.getBoundingClientRect(), x=close.getBoundingClientRect();
      const svg=close.querySelector('svg').getBoundingClientRect();
      const lineHeight=parseFloat(getComputedStyle(title).lineHeight);
      const textCenter=t.top+lineHeight/2;
      const error=Math.abs((svg.top+svg.bottom)/2-textCenter);
      if(error>0.1)throw Error(JSON.stringify({os,fontSize,state,multiline,withAction,
       textCenter,iconCenter:(svg.top+svg.bottom)/2,error,
       titleLineHeight:lineHeight,buttonLineHeight:getComputedStyle(close).lineHeight}));
      if(x.width!==18||x.height!==18)throw Error('close hit area changed');
      if(multiline&&t.height<=lineHeight)throw Error('multiline fixture did not wrap');
     }
    }
   }
  }
 }
}
'''
    webkit('<main class="hs-page overlay-content" style="height:844px">'
           + composer_markup() + '</main>', script, width, 844, theme)


if __name__ == "__main__":
    unittest.main()

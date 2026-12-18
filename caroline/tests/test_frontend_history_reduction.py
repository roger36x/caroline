"""A bounded history load is reported above the composer, never inside the conversation."""
import pytest
from test_frontend_composer_status_webkit import composer_markup
from frontend_context_webkit import webkit, function, pytestmark as needs_webkit  # noqa: F401

pytestmark = [needs_webkit, pytest.mark.desktop]


@pytest.mark.parametrize('width', [390, 1200])
def test_history_reduction_leaves_no_marker_in_the_conversation(webkit, width):
    script = '\n'.join(function('app-chat-core.js', name) for name in (
        'hsStateGeneration', 'hsTurnSettled')) + '\n'
    script += '\n'.join(function('app-chat-reconcile.js', name) for name in (
        'hsPour','hsMessageShape','hsViewShape','hsProcessShape','hsShapeSame','hsReconcileNow'))
    webkit('<main class="hs-page"><div id="stream"></div></main>', script + r"""
async function run() {
  const stream=document.getElementById('stream');
  DeskI18n.setLocale('zh');
  const historyReduction={reason:'context_over_budget',omittedRounds:320,loadedRounds:12,totalRounds:332,fullTail:true};
  const messages=[{info:{role:'assistant',id:'a',historyReduction},parts:[{type:'text',id:'p',text:'answer'}]}];
  const view=()=>{
    const holder=document.createElement('div');holder.textContent='answer';stream.replaceChildren(holder);
    const t={msgId:'a',holder,parts:new Map([['p',{type:'text',text:'answer'}]])};
    return {turns:[t],el:stream,stream,roles:new Map(),historyReady:true,turnGeneration:1};
  };
  for(const n of ['hsAskClose','hsFlush','hsFinalize','hsStatus','hsIndex','hsReconcile','hsSeen',
      'hsGoalSync','hsAgentsSync','hsTasksSync','hsEngineSync','hsBusy','hsFoot','hsTrimDom',
      'hsProcDone','hsCloseToolStep','hsPaint']) window[n]=()=>{};
  window.hsHidden=window.isInjected=window.hsSkipPart=()=>false;
  window.hsPart=v=>({turn:v.turns[0]});window.api=async()=>messages;
  function check(step){
    if(stream.querySelector('.hs-history-reduction,.hs-cmp') || /轮|历史|上下文过长/.test(stream.textContent))
      throw Error('history load reported inside the conversation: '+step);
  }
  const live=view();hsTurnSettled(live,{generation:1,historyReduction});check('live');
  await hsReconcileNow(live,{adopt:false});check('reconcile');
  const replay=view();hsPour(replay,messages);check('replay');
  const missed=view();await hsReconcileNow(missed,{adopt:false});check('missed idle');
}
""", width=width)


@pytest.mark.parametrize('width', [390, 1200])
def test_history_reduction_is_shown_above_the_composer(webkit, width):
    script = '\n'.join(function('app-chat-core.js', name) for name in (
        'hsEnvironment', 'hsEnvironmentRelevant', 'hsEnvironmentBegin', 'hsEnvironmentReadyDuration',
        'hsEnvironmentHide', 'hsEnvFull', 'hsEnvironmentToggle')) + r"""
const HS_MODEL_PROGRESS = new Set();
function hsContextStatusSync(){}
const assert=(value,message)=>{if(!value)throw Error(message);};
function run(){
  DeskI18n.setLocale('zh');
  const q=s=>document.querySelector(s), el=q('.hs-env'), v={envEl:el,engine:'pi',sid:'fixture'};
  const shown=node=>node.getBoundingClientRect().width>0;
  q('.hs-env-bar').onclick=()=>hsEnvironmentToggle(v);
  const label='仅载入最近 12 轮原文，共 332 轮';
  const detail='历史超过预算，完整历史保存在本机，可检索；更早的 320 轮只带入少量节选或未带入本轮'
    +'；按原回合载入的较早回合中，长工具输出可能只保留首尾';
  assert(!shown(el),'idle notice does not reserve space');
  hsEnvironment(v,{state:'ready',stage:'context_degraded',scope:'environment',label,details:[detail]});
  const text=q('.hs-env-t'), body=q('.hs-env-d'), review=q('.hs-env-chev');
  assert(shown(el)&&text.textContent===label,'notice is above the composer');
  assert(el.getBoundingClientRect().bottom<=q('.hs-inp').getBoundingClientRect().top+1,'notice sits above the input');
  for(const wide of ['仅载入最近 123 轮原文，共 1234 轮','仅载入最近 123 轮节选，共 1234 轮']){
    text.textContent=wide;assert(text.scrollWidth<=text.clientWidth+1,'four-digit totals fit on one line');
  }
  text.textContent=label;
  assert(text.scrollWidth<=text.clientWidth+1,'label fits on one line');
  assert(getComputedStyle(el).backgroundColor==='rgba(0, 0, 0, 0)','notice is not a card');
  assert(shown(review)&&!shown(body),'detail starts folded');
  review.click();
  assert(shown(body)&&body.textContent===detail,'detail opens in place');
  for (const node of [text,body,review]) {
    const r=node.getBoundingClientRect(), bounds=el.getBoundingClientRect();
    assert(r.left>=bounds.left&&r.right<=bounds.right+1,'notice contents fit the viewport');
  }
  assert(v.envTimer,'a ready notice clears itself');
  hsEnvironmentHide(v,true);assert(!shown(el),'hide releases space');
  hsEnvironment(v,{state:'ready',stage:'context_degraded'});
  assert(shown(el)===false || q('.hs-env-t').textContent!==label,'an ordinary turn shows no history notice');
}
"""
    webkit('<main class="hs-page overlay-content" style="height:844px">'
           + composer_markup() + '</main>', script, width, 844)

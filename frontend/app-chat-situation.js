// 会话页右侧信息栏：项目、制品、任务和记忆取工作流，回顾与变更只取当前会话。
// 只由页头按钮开合，不随窗口尺寸自动出现。始终以圆角卡片浮在会话右侧，开合偏好记在本地、各会话页共用。

const HS_SIT_PROJECT_LIMIT = 3;
const HS_SIT_ARTIFACT_LIMIT = 4;
const HS_SIT_DIR_LIMIT = 100;
// 与工作流项目菜单复用同一枚打开的文件夹，随主题继承文字颜色。
const HS_SIT_FOLDER_ICON = '<span class="ico-folder-open" aria-hidden="true"></span>';
// 会话区至少留 640px，侧栏至少留 320px；按实际主区宽度算，不按整窗宽度算。
const DESK_SIDE_SPLIT_MIN = 960;
const HS_SIT_COMPACT_MQ = '(hover: none) and (pointer: coarse), (max-width: 820px), (max-height: 520px) and (pointer: coarse)';

// iOS 主屏窗口偶尔把 pointer 媒体特征报成桌面值，用屏幕短边和触点识别这类设备。
function hsSituationTouchFallback() {
  const screenShort = Math.min(Number(screen.width) || innerWidth, Number(screen.height) || innerHeight);
  return Number(navigator.maxTouchPoints || 0) > 0 && screenShort <= 820;
}

function hsSituationCompact(el) {
  const mediaMobile = !!(window.matchMedia && window.matchMedia(HS_SIT_COMPACT_MQ).matches);
  const width = el?.getBoundingClientRect().width || innerWidth;
  return mediaMobile || hsSituationTouchFallback() || width < DESK_SIDE_SPLIT_MIN;
}

function hsSituationMarkup() {
  const addIcon = '<svg class="hs-sit-action-icon" viewBox="0 0 16 16" aria-hidden="true"><path d="M4 8h8M8 4v8"/></svg>';
  return '<aside class="hs-sit" aria-label="会话上下文">'
    + '<section class="hs-sit-sec hs-sit-artifacts' + (hsSituationArtifactsFolded() ? ' collapsed' : '') + '">'
      + '<button type="button" class="hs-sit-head hs-sit-artifact-head" aria-expanded="'
        + (hsSituationArtifactsFolded() ? 'false' : 'true') + '">'
        + '<h2>最近制品</h2><span class="hs-sit-artifact-count" hidden></span>'
        + '<svg class="appr-chev" viewBox="0 0 16 16" aria-hidden="true"><path d="m4 6 4 4 4-4"/></svg>'
      + '</button>'
      + '<div class="hs-sit-artifact-search" hidden>'
        + '<svg class="hs-sit-artifact-search-icon" viewBox="0 0 16 16" aria-hidden="true"><circle cx="7" cy="7" r="4.5"/><path d="m10.5 10.5 3 3"/></svg>'
        + '<input type="search" class="hs-sit-artifact-filter" placeholder="搜索制品…" aria-label="搜索制品…" autocomplete="off" spellcheck="false">'
        + '<button type="button" class="hs-sit-artifact-clear" aria-label="清空" hidden>×</button>'
      + '</div>'
      + '<div class="hs-sit-artifact-list"><div class="hs-sit-muted">加载中…</div></div>'
      + '<button type="button" class="hs-sit-artifact-more" hidden></button>'
    + '</section>'
    + '<section class="hs-sit-sec hs-sit-tasks" hidden>'
      + '<div class="hs-sit-tasks-bar">'
        + '<button type="button" class="hs-sit-head hs-sit-tasks-head" aria-expanded="false">'
          + '<h2>任务</h2><span class="hs-sit-tasks-count" hidden></span>'
          + '<svg class="hs-sit-action-icon appr-chev" viewBox="0 0 16 16" aria-hidden="true"><path d="m4 6 4 4 4-4"/></svg>'
        + '</button>'
        + '<button type="button" class="hs-sit-task-add" aria-label="新建任务" aria-haspopup="dialog" disabled>' + addIcon + '</button>'
      + '</div>'
      + '<p class="hs-sit-task-status hs-sit-muted" role="status" hidden></p>'
      + '<div class="hs-sit-tasks-body" hidden><div class="hs-sit-task-list" hidden></div></div>'
    + '</section>'
    // 与任务分区同一套样式；侧栏不显示安排，这里是它的固定入口，没有安排时也保留。
    + '<section class="hs-sit-sec hs-sit-arrangements hs-sit-tasks">'
      + '<div class="hs-sit-tasks-bar">'
        + '<button type="button" class="hs-sit-head hs-sit-tasks-head" aria-expanded="false">'
          + '<h2>安排</h2><span class="hs-sit-tasks-count" hidden></span>'
          + '<svg class="hs-sit-action-icon appr-chev" viewBox="0 0 16 16" aria-hidden="true"><path d="m4 6 4 4 4-4"/></svg>'
        + '</button>'
        + '<button type="button" class="hs-sit-task-add" aria-label="新建安排" aria-haspopup="dialog">' + addIcon + '</button>'
      + '</div>'
      + '<p class="hs-sit-task-status hs-sit-muted" role="status" hidden></p>'
      + '<div class="hs-sit-tasks-body" hidden><div class="hs-sit-task-list" hidden></div>'
        + '<button type="button" class="hs-sit-project-more hs-sit-arrangements-all"></button></div>'
    + '</section>'
    + '<section class="hs-sit-sec hs-sit-records">'
      + '<h2 class="hs-sit-records-title">项目与记录</h2>'
      + '<section class="hs-sit-sec hs-sit-projects">'
        + '<span class="hs-sit-head"><h2>项目</h2>'
          + '<button type="button" class="hs-sit-project-add" aria-label="添加项目" disabled>' + addIcon + '</button></span>'
        + '<div class="hs-sit-project-list"><div class="hs-sit-muted">加载中…</div></div>'
        + '<button type="button" class="hs-sit-project-more" hidden></button>'
      + '</section>'
      + '<button type="button" class="hs-sit-sec hs-sit-changes" disabled>'
        + '<span class="hs-sit-change-title">变更</span><span class="hs-sit-change-stat">'
          + '<span class="hs-cadd">+0</span><span class="hs-cdel">-0</span>'
        + '</span>'
      + '</button>'
      + '<section class="hs-sit-sec hs-sit-memory' + (hsSituationMemoryFolded() ? ' collapsed' : '') + '">'
        + '<div class="hs-sit-memory-bar">'
          + '<button type="button" class="hs-sit-head hs-sit-memory-head" aria-expanded="'
            + (hsSituationMemoryFolded() ? 'false' : 'true') + '">'
            + '<h2>项目记忆</h2>'
            + '<svg class="appr-chev" viewBox="0 0 16 16" aria-hidden="true"><path d="m4 6 4 4 4-4"/></svg>'
          + '</button>'
          + '<button type="button" class="hs-sit-memory-open" hidden>完整阅读</button></div>'
        + '<div class="hs-sit-memory-body md"><div class="hs-sit-muted">加载中…</div></div>'
      + '</section>'
      + '<section class="hs-sit-sec hs-sit-recap" hidden>'
        + '<span class="hs-sit-head"><h2>回顾</h2><span class="hs-sit-recap-time"></span></span>'
        + '<div class="hs-sit-recap-text hs-sit-muted"></div>'
      + '</section>'
      // 有待办时，审批组件把同一个列表移到制品上方。
      + '<section class="hs-sit-sec hs-sit-approvals collapsed" hidden>'
        + '<div class="hs-sit-approval-bar">'
          + '<button type="button" class="hs-sit-head hs-sit-approval-head" aria-expanded="false">'
            + '<h2>审批记录</h2>'
            + '<span class="hs-sit-approval-count" aria-live="polite" hidden></span>'
            + '<svg class="appr-chev" viewBox="0 0 16 16" aria-hidden="true"><path d="m4 6 4 4 4-4"/></svg>'
          + '</button>'
          + '<button type="button" class="hs-sit-approval-clear" hidden>清空</button>'
        + '</div>'
        + '<div class="hs-sit-approval-host"></div>'
      + '</section>'
    + '</section>'
  + '</aside>';
}

const HS_SIT_ARTIFACT_FOLD_KEY = 'cd_sit_artifacts_folded';
const HS_SIT_MEMORY_FOLD_KEY = 'cd_sit_memory_folded';
const HS_SIT_OPEN_KEY = 'cd_sit_open';

// 默认收起：信息栏只在用户明确打开后出现。
function hsSituationPrefOpen() {
  try { return localStorage.getItem(HS_SIT_OPEN_KEY) === '1'; } catch { return false; }
}

function hsSituationSetPrefOpen(open) {
  try { localStorage.setItem(HS_SIT_OPEN_KEY, open ? '1' : '0'); } catch {}
  if (typeof _hsViews === 'undefined') return;
  for (const view of _hsViews.values()) {
    if (view && view.el) view.el.classList.toggle('hs-sit-open', open);
  }
}

function hsSituationVisible(v) {
  const sit = v && v.el && v.el.querySelector('.hs-sit');
  return !!sit && sit.offsetParent !== null;
}

function hsSituationAfterToggle(v, open) {
  if (open) hsSituationSync(v, true);
  if (typeof apprRehost === 'function') apprRehost(true);
  if (typeof syncOverlayCornerAction === 'function') syncOverlayCornerAction();
}

// Static labels of the info panel. Dynamic rows bind their own text when painted.
function hsSituationI18n(el) {
  const bind = (selector, key, attr = 'text') => DeskI18n.bind(el.querySelector(selector), key, {}, attr);
  bind('.hs-sit', 'sit.label', 'aria-label');
  bind('.hs-sit-approval-head h2', 'sit.approvals.recent');
  bind('.hs-sit-records-title', 'sit.records');
  bind('.hs-sit-approval-clear', 'sit.clear');
  bind('.hs-sit-tasks-head h2', 'ctx.task');
  bind('.hs-sit-task-add', 'sit.newTask', 'aria-label');
  bind('.hs-sit-arrangements h2', 'nav.arrangements');
  bind('.hs-sit-arrangements .hs-sit-task-add', 'arr.new', 'aria-label');
  bind('.hs-sit-arrangements-all', 'sit.allArrangements');
  bind('.hs-sit-projects .hs-sit-head h2', 'sit.projects');
  bind('.hs-sit-artifact-head h2', 'sit.artifacts');
  bind('.hs-sit-artifact-filter', 'sit.filterArtifacts', 'placeholder');
  bind('.hs-sit-artifact-filter', 'sit.filterArtifacts', 'aria-label');
  bind('.hs-sit-artifact-clear', 'sit.clear', 'aria-label');
  bind('.hs-sit-recap .hs-sit-head h2', 'sit.recap');
  bind('.hs-sit-change-title', 'sit.changes');
  bind('.hs-sit-memory h2', 'sit.memory');
  bind('.hs-sit-memory-open', 'sit.memoryOpen');
  bind('.hs-sit-memory-body > .hs-sit-muted', 'common.loading');
  el.querySelectorAll('.hs-sit-project-list > .hs-sit-muted, .hs-sit-artifact-list > .hs-sit-muted')
    .forEach((node) => DeskI18n.bind(node, 'common.loading'));
}

function hsSituationArtifactsFolded() {
  try { return localStorage.getItem(HS_SIT_ARTIFACT_FOLD_KEY) === '1'; } catch { return false; }
}

function hsSituationApplyFold(el, folded) {
  const sec = el && el.querySelector('.hs-sit-artifacts');
  if (!sec) return;
  sec.classList.toggle('collapsed', folded);
  const head = sec.querySelector('.hs-sit-artifact-head');
  if (head) head.setAttribute('aria-expanded', String(!folded));
}

function hsSituationFoldArtifacts(v, folded) {
  try { localStorage.setItem(HS_SIT_ARTIFACT_FOLD_KEY, folded ? '1' : '0'); } catch {}
  hsSituationApplyFold(v && v.el, folded);
  // 每个会话页各有一张卡。折叠是这一栏的意愿,不是这一页的:开着的其它页一起跟上,
  // 否则切过去看到的还是上一个状态,像是没记住。
  if (typeof _hsViews === 'undefined') return;
  for (const view of _hsViews.values()) {
    if (view && view.el && !(v && view.el === v.el)) hsSituationApplyFold(view.el, folded);
  }
}

function hsSituationMemoryFolded() {
  try { return localStorage.getItem(HS_SIT_MEMORY_FOLD_KEY) !== '0'; } catch { return true; }
}

function hsSituationApplyMemoryFold(el, folded) {
  const sec = el && el.querySelector('.hs-sit-memory');
  if (!sec) return;
  sec.classList.toggle('collapsed', folded);
  const head = sec.querySelector('.hs-sit-memory-head');
  if (head) head.setAttribute('aria-expanded', String(!folded));
}

function hsSituationFoldMemory(v, folded) {
  try { localStorage.setItem(HS_SIT_MEMORY_FOLD_KEY, folded ? '1' : '0'); } catch {}
  const views = new Set([v]);
  if (typeof _hsViews !== 'undefined') for (const view of _hsViews.values()) views.add(view);
  for (const view of views) {
    if (!view || !view.el) continue;
    hsSituationApplyMemoryFold(view.el, folded);
    if (!folded) hsSituationSyncMemory(view);
  }
}

function hsSituationCurrentView() {
  if (typeof pActive === 'undefined' || !pActive || !pActive.el
      || typeof _hsViews === 'undefined') return null;
  for (const v of _hsViews.values()) if (v && v.el === pActive.el) return v;
  return null;
}

// 页头按钮的状态。inline 恒为 false：信息栏不再有「自动常驻、按钮失效」的一档。
function hsSituationCornerState() {
  const v = hsSituationCurrentView();
  if (!v || !v.el || !v.el.querySelector('.hs-sit'))
    return { available: false, inline: false, open: false };
  // 审阅与飞书引用仍按可用宽度切换；信息栏始终是右侧抽屉，不消费这个断点。
  const classes = v.el.classList;
  classes.toggle('hs-sit-compact', hsSituationCompact(v.el));
  classes.toggle('hs-touch-gutters', hsSituationTouchFallback());
  const available = !classes.contains('rv-on') && !classes.contains('lr-on');
  const open = available && classes.contains('hs-sit-open');
  // 收起时不取信息；侧栏按已记住的意愿出现时，此刻补取一次。
  if (open && !v.situation && !v.situationBusy) hsSituationSync(v, true);
  return { available, inline: false, open };
}

function hsSituationToggleActive() {
  const v = hsSituationCurrentView();
  const state = hsSituationCornerState();
  if (!v || !state.available) return false;
  const open = !state.open;
  hsSituationSetPrefOpen(open);
  hsSituationAfterToggle(v, open);
  return true;
}

// 点信息栏以外的会话区或左侧会话栏时自动收起。挂在 body 上的弹窗、菜单和预览
// 不在 #overlay / #panel 里，点它们不会收起，避免从信息栏打开的对话框一点就关掉。
document.addEventListener('pointerdown', (ev) => {
  const t = ev.target;
  if (!(t instanceof Element) || !t.isConnected) return;
  if (!t.closest('#overlay, #panel')) return;
  if (t.closest('.hs-sit, #ov-info')) return;
  const v = hsSituationCurrentView();
  if (!v || !v.el.classList.contains('hs-sit-open')) return;
  if (!hsSituationCornerState().open) return;
  hsSituationSetPrefOpen(false);
  hsSituationAfterToggle(v, false);
}, true);

function hsSituationAgo(ts) {
  const n = Number(ts || 0);
  if (!n) return '';
  const sec = Math.max(0, Math.round((Date.now() - n) / 1000));
  if (sec < 10) return DeskI18n.t('time.justNow');
  if (sec < 60) return DeskI18n.t('time.seconds', { n: sec });
  if (sec < 3600) return DeskI18n.t('time.minutes', { n: Math.round(sec / 60) });
  if (sec < 86400) return DeskI18n.t('time.hours', { n: Math.round(sec / 3600) });
  return new Date(n).toLocaleDateString(DeskI18n.tag, { month: 'numeric', day: 'numeric' });
}

let _hsSituationTip = null;
let _hsSituationTipTimer = 0;
let _hsSituationTipAnchor = null;

function hsSituationTipHide(anchor) {
  if (anchor && _hsSituationTipAnchor !== anchor) return;
  clearTimeout(_hsSituationTipTimer);
  _hsSituationTipTimer = 0;
  _hsSituationTipAnchor = null;
  if (!_hsSituationTip) return;
  _hsSituationTip.classList.remove('show');
  _hsSituationTip.setAttribute('aria-hidden', 'true');
}

function hsSituationTipShow(el, text) {
  hsSituationTipHide();
  _hsSituationTipAnchor = el;
  _hsSituationTipTimer = setTimeout(() => {
    if (!el.isConnected || _hsSituationTipAnchor !== el) return;
    if (!_hsSituationTip) {
      _hsSituationTip = document.createElement('div');
      _hsSituationTip.id = 'hs-sit-tooltip';
      _hsSituationTip.className = 'hs-sit-tooltip';
      _hsSituationTip.setAttribute('role', 'tooltip');
      _hsSituationTip.setAttribute('aria-hidden', 'true');
      document.body.appendChild(_hsSituationTip);
      addEventListener('resize', () => hsSituationTipHide(), { passive: true });
      addEventListener('scroll', () => hsSituationTipHide(), { capture: true, passive: true });
    }
    _hsSituationTip.textContent = text;
    _hsSituationTip.classList.remove('show');
    _hsSituationTip.style.width = 'max-content';
    _hsSituationTip.style.maxWidth = Math.min(360, innerWidth - 24) + 'px';
    _hsSituationTip.style.left = '0px';
    _hsSituationTip.style.top = '0px';
    _hsSituationTip.setAttribute('aria-hidden', 'false');
    const rect = el.getBoundingClientRect();
    const width = _hsSituationTip.offsetWidth;
    const height = _hsSituationTip.offsetHeight;
    const pad = 12, gap = 10;
    const left = Math.max(pad, Math.min(innerWidth - width - pad, rect.right - width));
    const below = rect.bottom + gap;
    const above = rect.top - height - gap;
    const useAbove = below + height > innerHeight - pad && above >= pad;
    _hsSituationTip.dataset.side = useAbove ? 'above' : 'below';
    _hsSituationTip.style.left = Math.round(left) + 'px';
    _hsSituationTip.style.top = Math.round(useAbove ? above : Math.min(below, innerHeight - height - pad)) + 'px';
    requestAnimationFrame(() => _hsSituationTip && _hsSituationTip.classList.add('show'));
  }, 260);
}

function hsSituationTipBind(el, text, truncatedOnly = false) {
  if (!el) return;
  const full = String(text || '');
  el.removeAttribute('title');
  el.removeAttribute('aria-label');
  el.onmouseenter = null;
  el.onmouseleave = null;
  hsSituationTipHide(el);
  if (!full.trim()) return;
  const bind = () => {
    if (!el.isConnected) return;
    if (truncatedOnly) {
      const clipped = el.scrollHeight > el.clientHeight + 1 || el.scrollWidth > el.clientWidth + 1;
      if (!clipped) return;
    }
    el.setAttribute('aria-label', full);
    el.onmouseenter = () => hsSituationTipShow(el, full);
    el.onmouseleave = () => hsSituationTipHide(el);
  };
  if (truncatedOnly) requestAnimationFrame(bind);
  else bind();
}

function hsSituationTruncatedTitle(el, text) {
  hsSituationTipBind(el, text, true);
}

function hsSituationCombinedTurn(v) {
  const parts = new Map();
  let i = 0;
  for (const turn of v.turns || []) {
    if (!turn || !(turn.parts instanceof Map)) continue;
    for (const part of turn.parts.values()) parts.set('sit-' + (i++), part);
  }
  return { parts };
}

function hsSituationPaintChanges(v) {
  const row = v.el.querySelector('.hs-sit-changes');
  if (!row || typeof hsRvCollect !== 'function') return;
  const turn = hsSituationCombinedTurn(v);
  const files = hsRvCollect(turn);
  const add = files.reduce((n, file) => n + file.add, 0);
  const del = files.reduce((n, file) => n + file.del, 0);
  const stat = row.querySelector('.hs-sit-change-stat');
  stat.innerHTML = '<span class="hs-cadd">+' + add + '</span>'
    + '<span class="hs-cdel">-' + del + '</span>';
  row.disabled = !files.length;
  row._turn = turn;
}

function hsSituationOpenProject(project) {
  const path = String((project && (project.path || project.dir)) || '');
  if (!path || typeof openFilesPage !== 'function') return;
  const id = path.startsWith('abs:') ? path : 'abs:' + path;
  const name = String(project.name || path.replace(/\/+$/, '').split('/').pop() || path);
  // 文件应用先留在会话右侧，用户需要时再从侧栏扩成主页面。
  const page = openFilesPage({ id, name }, false);
  if (page && typeof showAppSide === 'function') showAppSide(page);
}

function hsSituationPaint(v, data) {
  v.situation = data || {};
  const projects = Array.isArray(v.situation.projects) ? v.situation.projects : [];
  const list = v.el.querySelector('.hs-sit-project-list');
  list.innerHTML = projects.length ? projects.map((project, i) =>
    '<button type="button" class="hs-sit-project' + (i >= HS_SIT_PROJECT_LIMIT ? ' hs-sit-project-extra' : '')
      + '" data-project-index="' + i + '">'
      + '<span class="hs-sit-icon" aria-hidden="true">' + HS_SIT_FOLDER_ICON + '</span>'
      + '<span class="hs-sit-project-name">' + hsEsc(project.name || project.path || '未命名项目') + '</span>'
      + (project.branch ? '<span class="hs-sit-branch">' + hsEsc(project.branch) + '</span>' : '')
    + '</button>').join('') : '<div class="hs-sit-muted">还没有关联项目</div>';
  if (!projects.length) DeskI18n.bind(list.firstChild, 'sit.noProjects');
  list.querySelectorAll('.hs-sit-project').forEach((row) => {
    row.onclick = () => hsSituationOpenProject(projects[Number(row.dataset.projectIndex)]);
    hsSituationTipBind(row, DeskI18n.t('sit.openInIde'));
  });
  const more = v.el.querySelector('.hs-sit-project-more');
  more.hidden = projects.length <= HS_SIT_PROJECT_LIMIT;
  DeskI18n.bind(more, 'sit.moreProjects', { count: projects.length });
  v.el.querySelector('.hs-sit-projects').classList.remove('open');
  v.el.querySelector('.hs-sit-project-add').disabled = !v.situation.domain;

  hsSituationSyncArtifacts(v);
  hsSituationSyncMemory(v);

  const recap = v.situation.recap || null;
  const recapText = recap && recap.text ? String(recap.text) : '';
  const recapSection = v.el.querySelector('.hs-sit-recap');
  recapSection.hidden = !recapText.trim();
  const recapEl = recapSection.querySelector('.hs-sit-recap-text');
  DeskI18n.plain(recapEl, recapText);
  hsSituationTruncatedTitle(recapEl, recapText);
  recapSection.querySelector('.hs-sit-recap-time').textContent = recap ? hsSituationAgo(recap.updated) : '';
  hsSituationPaintChanges(v);
}

// 制品:这个工作流做出过什么——文档、demo、预览页,不含代码。清单来自
// domains/<工作流>/artifacts/,目录里有什么就列什么;外部链接(预览页、飞书文档)由
// 同目录的 index.jsonl 补进来。写文件那一步本身就是登记,不另设一个要人记得调的动作。
function hsSituationArtifactIcon(item) {
  if (item.external || item.kind === 'link') return ICONS.link;
  if (item.entry || item.kind === 'dir') return HS_SIT_FOLDER_ICON;
  switch (item.kind) {
    case 'doc': return ICONS.note;
    case 'image': return ICONS.image;
    case 'demo': return ICONS.code;
    case 'page': return ICONS.browser;
    case 'data': return ICONS.braces;
    default: return ICONS.file;
  }
}

function hsSituationOpenArtifact(v, item) {
  if (!item) return;
  if (item.external) {
    if (typeof openExternal === 'function') openExternal(item.ref);
    return;
  }
  const domain = String(((v.situation || {}).domain) || '').split(':', 1)[0];
  const path = item.entry || item.path || '';
  if (domain && path && typeof openFileBrowser === 'function') {
    // 制品始终落在工作区的 domains/<工作流>/artifacts/，不在工作流引用的代码仓。
    // _desktop 的文件根也是整个工作区，不能直接拿工作流相对路径去读。
    openFileBrowser('_desktop', 'domains/' + domain + '/' + path, '', true, !item.entry && item.kind === 'dir');
  }
}

function hsSituationArtifactCleanTitle(item) {
  const raw = String((item && (item.title || item.ref)) || '');
  if (!item || item.external) return raw;
  const cleaned = raw.replace(/[-_·\s]+(?:20\d{6}|20\d{2}[-_.]\d{2}[-_.]\d{2})$/, '');
  return cleaned || raw;
}

function hsSituationArtifactClusters(items) {
  const list = Array.isArray(items) ? items : [];
  const titles = list.map((item) => hsSituationArtifactCleanTitle(item));
  const stemOf = (title) => {
    const ver = title.match(/^(.+?)[-_·\s]+[vV]\d+(?:\.\d+)?$/);
    if (ver && ver[1].length >= 3) return ver[1];
    const delim = title.match(/^([^\s\-_·:：]{2,24})(?:[\-_·]+|\s+·\s*)(.+)$/);
    if (delim) {
      let tok = delim[1];
      if (/^caroline$/i.test(tok)) {
        const sub = delim[2].match(/^([^\s\-_·:：]{2,12})/);
        if (sub) {
          const subHead = sub[1].replace(/(?:页.*|标签.*)$/, '');
          if (subHead.length >= 2) tok = tok + '-' + subHead;
        }
      }
      const hasCjk = /[\u4e00-\u9fff]/.test(tok);
      if ((hasCjk && tok.length >= 2) || (!hasCjk && tok.length >= 3)) return tok;
    }
    return '';
  };
  const keys = titles.map(stemOf);
  const cjkCount = (s) => (String(s).match(/[\u4e00-\u9fff]/g) || []).length;
  const unkeyed = [];
  for (let i = 0; i < keys.length; i++) if (!keys[i]) unkeyed.push(i);
  for (const i of unkeyed) {
    let best = '';
    for (const j of unkeyed) {
      if (i === j) continue;
      const lim = Math.min(titles[i].length, titles[j].length);
      let k = 0;
      while (k < lim && titles[i][k] === titles[j][k]) k++;
      const p = titles[i].slice(0, k).replace(/[-_·\s0-9]+$/, '').replace(/[A-Za-z]+$/, (m, off, str) => (off > 0 && /[\u4e00-\u9fff]/.test(str[off - 1]) ? '' : m));
      if (p.length >= 3 && cjkCount(p) >= 3) {
        if (!best || p.length < best.length) best = p;
      }
    }
    if (best) keys[i] = best.slice(0, 6);
  }
  const counts = new Map();
  for (const key of keys) if (key) counts.set(key, (counts.get(key) || 0) + 1);
  // 吸收同前缀变体：如 "2026年Q4核心进展-汇报稿" 归入已成组的 "2026年Q4"。
  const activeStems = [...counts.entries()].filter(([k, n]) => n >= 2 && k.length >= 4)
    .map(([k]) => k).sort((a, b) => b.length - a.length);
  if (activeStems.length) {
    for (let i = 0; i < keys.length; i++) {
      if (keys[i] && (counts.get(keys[i]) || 0) >= 2) continue;
      const match = activeStems.find((stem) => titles[i].startsWith(stem) && titles[i].length > stem.length);
      if (match) {
        keys[i] = match;
        counts.set(match, (counts.get(match) || 0) + 1);
      }
    }
  }
  const entries = [];
  const groups = new Map();
  list.forEach((item, index) => {
    const key = keys[index];
    const title = titles[index];
    const member = { item, index, title };
    if (key && (counts.get(key) || 0) >= 2) {
      let group = groups.get(key);
      if (!group) {
        group = { type: 'series', key, at: Number(item && item.at) || 0, members: [] };
        groups.set(key, group);
        entries.push(group);
      }
      group.members.push(member);
    } else {
      entries.push({ type: 'single', at: Number(item && item.at) || 0, member });
    }
  });
  return entries;
}

// 目录里的文件没有后端给的 kind,按扩展名归类,与 caroline/lib/artifacts.py 的 _EXT_KIND 一致。
function hsSituationFileKind(name) {
  const ext = (String(name).toLowerCase().match(/\.([^.]+)$/) || [])[1] || '';
  if (/^(md|markdown|txt|pdf|docx)$/.test(ext)) return 'doc';
  if (/^html?$/.test(ext)) return 'page';
  if (/^(png|jpe?g|gif|webp|svg|excalidraw)$/.test(ext)) return 'image';
  if (/^(csv|jsonl?|tsv|xlsx)$/.test(ext)) return 'data';
  return 'other';
}

// 目录型制品就地展开。内容在展开时才读取,重画时从 v.artifactDirs 取,不会合上也不重复请求。
function hsSituationDirHtml(v, path, label, extraClass) {
  const key = 'dir:' + path;
  const isOpen = v.artifactOpenSeries.has(key);
  const row = v.artifactDirs.get(path);
  const muted = (text) => '<div class="hs-sit-muted">' + hsEsc(text) + '</div>';
  let body = '';
  if (isOpen) {
    const items = row && row.items;
    if (row && row.error) body = muted(DeskI18n.t('sit.dirUnavailable'));
    else if (!items) body = muted(DeskI18n.t('common.loading'));
    else if (!items.length) body = muted(DeskI18n.t('sit.dirEmpty'));
    else {
      body = items.slice(0, HS_SIT_DIR_LIMIT).map((item) => item.type === 'dir'
        ? hsSituationDirHtml(v, path + '/' + item.name, hsEsc(item.name), '')
        : '<button type="button" class="hs-sit-artifact" data-artifact-file="' + hsEsc(path + '/' + item.name) + '">'
          + '<span class="hs-sit-icon" aria-hidden="true">'
          + hsSituationArtifactIcon({ kind: hsSituationFileKind(item.name) }) + '</span>'
          + '<span class="hs-sit-artifact-name">' + hsEsc(item.name) + '</span></button>').join('');
      if (items.length > HS_SIT_DIR_LIMIT) {
        body += muted(DeskI18n.t('sit.dirLimited', { shown: HS_SIT_DIR_LIMIT, count: items.length }));
      }
    }
  }
  return '<div class="hs-sit-artifact-series' + (isOpen ? ' open' : '') + (extraClass ? ' ' + extraClass : '') + '">'
    + '<button type="button" class="hs-sit-artifact-group" data-series-key="' + hsEsc(key)
      + '" data-dir-path="' + hsEsc(path) + '" aria-expanded="' + isOpen + '">'
      + '<span class="hs-sit-icon" aria-hidden="true">' + HS_SIT_FOLDER_ICON + '</span>'
      + '<span class="hs-sit-artifact-group-name">' + label + '</span>'
      + '<span class="hs-sit-artifact-group-pill">' + (row && row.items ? row.items.length + ' ' : '')
        + '<span aria-hidden="true">' + (isOpen ? '▾' : '▸') + '</span></span>'
    + '</button><div class="hs-sit-artifact-children">' + body + '</div></div>';
}

async function hsSituationLoadDir(v, path, at) {
  const dirs = v.artifactDirs;
  const domain = String(((v.situation || {}).domain) || '').split(':', 1)[0];
  const row = { at, items: (dirs.get(path) || {}).items };
  dirs.set(path, row);
  try {
    const data = await api('/workbench/fs?root=_desktop&path='
      + encodeURIComponent('domains/' + domain + '/' + path), { timeout: 30000 });
    if (!data || !Array.isArray(data.items)) throw new Error('bad directory listing');
    row.items = data.items;
  } catch (error) {
    row.error = true;
    console.warn('制品目录读取失败', path, error);
  }
  // 途中切了助理或又读了一次:旧结果不画。
  if (v.artifactDirs === dirs && dirs.get(path) === row) hsSituationPaintArtifacts(v);
}

function hsSituationPaintArtifacts(v) {
  const sec = v.el.querySelector('.hs-sit-artifacts');
  const list = v.el.querySelector('.hs-sit-artifact-list');
  const more = v.el.querySelector('.hs-sit-artifact-more');
  const count = v.el.querySelector('.hs-sit-artifact-count');
  const searchWrap = v.el.querySelector('.hs-sit-artifact-search');
  if (!list || !sec) return;
  const domain = String(((v.situation || {}).domain) || '');
  if (v.artifactDomain !== undefined && v.artifactDomain !== domain) {
    v.artifactQuery = '';
    v.artifactOpenSeries = new Set();
    v.artifactDirs = new Map();
    const filterInput = v.el.querySelector('.hs-sit-artifact-filter');
    if (filterInput) filterInput.value = '';
    const clearBtn = v.el.querySelector('.hs-sit-artifact-clear');
    if (clearBtn) clearBtn.hidden = true;
    sec.classList.remove('open', 'filtering', 'series-open');
  }
  v.artifactDomain = domain;
  const items = Array.isArray(v.artifacts) ? v.artifacts : [];
  // 数出来才显示。加载中与取不到时藏起来——空胶囊是一枚没有内容的灰块,比不显示更费解。
  count.textContent = String(items.length);
  count.hidden = false;
  if (searchWrap) searchWrap.hidden = items.length <= HS_SIT_ARTIFACT_LIMIT;
  if (!items.length) {
    sec.classList.remove('open', 'filtering', 'series-open');
    list.innerHTML = '<div class="hs-sit-muted">还没有制品。写进助理的 artifacts/ 目录即可出现在这里。</div>';
    DeskI18n.bind(list.firstChild, 'sit.noArtifacts');
    more.hidden = true;
    return;
  }
  const query = String(v.artifactQuery || '').trim().toLowerCase();
  const openSeries = v.artifactOpenSeries instanceof Set ? v.artifactOpenSeries : (v.artifactOpenSeries = new Set());
  if (!(v.artifactDirs instanceof Map)) v.artifactDirs = new Map();
  // 重画会换掉按钮,键盘焦点要还给同一个组头。
  const focusedKey = list.contains(document.activeElement) ? document.activeElement.dataset.seriesKey : '';
  sec.classList.toggle('filtering', Boolean(query));
  const rowHtml = (member, extraClass, seriesKey) => {
    let label = hsEsc(member.title);
    if (seriesKey && member.title.startsWith(seriesKey) && member.title.length > seriesKey.length) {
      const rest = member.title.slice(seriesKey.length).replace(/^[-_·\s]+/, '');
      if (rest) label = '<span class="hs-sit-artifact-prefix">' + hsEsc(seriesKey) + ' · </span>' + hsEsc(rest);
    }
    if (member.item.kind === 'dir' && !member.item.entry && member.item.path) {
      return hsSituationDirHtml(v, member.item.path, label, extraClass);
    }
    return '<button type="button" class="hs-sit-artifact' + (extraClass ? ' ' + extraClass : '')
      + '" data-artifact-index="' + member.index + '">'
      + '<span class="hs-sit-icon" aria-hidden="true">' + hsSituationArtifactIcon(member.item) + '</span>'
      + '<span class="hs-sit-artifact-name">' + label + '</span>'
      + '</button>';
  };
  if (query) {
    const matched = [];
    items.forEach((item, index) => {
      const title = hsSituationArtifactCleanTitle(item);
      const hay = (title + '\n' + (item.title || '') + '\n' + (item.ref || '') + '\n' + (item.note || '')).toLowerCase();
      if (hay.includes(query)) matched.push({ item, index, title });
    });
    if (!matched.length) {
      list.innerHTML = '<div class="hs-sit-muted">无匹配制品</div>';
      DeskI18n.bind(list.firstChild, 'sit.noArtifactMatch');
    } else {
      list.innerHTML = matched.map((m) => rowHtml(m, '', '')).join('');
    }
    more.hidden = true;
  } else {
    const entries = hsSituationArtifactClusters(items);
    const now = new Date();
    const todayStart = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
    const yesterdayStart = todayStart - 86400000;
    const bucketOf = (at) => {
      const ts = Number(at) || 0;
      if (ts <= 0) return '';
      if (ts >= todayStart) return 'sit.time.today';
      if (ts >= yesterdayStart) return 'sit.time.yesterday';
      return 'sit.time.earlier';
    };
    let lastBucket = '';
    const html = [];
    entries.forEach((entry, entryIndex) => {
      const extra = entryIndex >= HS_SIT_ARTIFACT_LIMIT ? 'hs-sit-artifact-extra' : '';
      const bucket = bucketOf(entry.at);
      if (bucket && bucket !== lastBucket) {
        lastBucket = bucket;
        html.push('<div class="hs-sit-artifact-time" data-time-key="' + bucket + '">' + hsEsc(DeskI18n.t(bucket)) + '</div>');
      }
      if (entry.type === 'single') {
        html.push(rowHtml(entry.member, extra, ''));
      } else {
        const isOpen = openSeries.has(entry.key);
        html.push('<div class="hs-sit-artifact-series' + (isOpen ? ' open' : '') + (extra ? ' ' + extra : '') + '">'
          + '<button type="button" class="hs-sit-artifact-group" data-series-key="' + hsEsc(entry.key)
            + '" aria-expanded="' + (isOpen ? 'true' : 'false') + '">'
            + '<span class="hs-sit-icon" aria-hidden="true">' + HS_SIT_FOLDER_ICON + '</span>'
            + '<span class="hs-sit-artifact-group-name">' + hsEsc(entry.key) + '</span>'
            + '<span class="hs-sit-artifact-group-pill">' + entry.members.length
              + ' <span aria-hidden="true">' + (isOpen ? '▾' : '▸') + '</span></span>'
          + '</button>'
          + '<div class="hs-sit-artifact-children">'
            + entry.members.map((m) => rowHtml(m, '', entry.key)).join('')
          + '</div>'
          + '</div>');
      }
    });
    list.innerHTML = html.join('');
    list.querySelectorAll('.hs-sit-artifact-time').forEach((node) => {
      if (node.dataset.timeKey) DeskI18n.bind(node, node.dataset.timeKey);
    });
    sec.classList.toggle('series-open', Boolean(list.querySelector('.hs-sit-artifact-series.open')));
    more.hidden = entries.length <= HS_SIT_ARTIFACT_LIMIT;
    DeskI18n.bind(more, sec.classList.contains('open') ? 'common.less' : 'sit.moreArtifacts', { count: items.length });
  }
  list.querySelectorAll('.hs-sit-artifact').forEach((row) => {
    const file = row.dataset.artifactFile;
    const item = file ? { path: file, ref: file.split('/').pop() } : items[Number(row.dataset.artifactIndex)];
    row.onclick = () => hsSituationOpenArtifact(v, item);
    hsSituationTipBind(row, item && item.note ? item.note : (item ? item.ref : ''));
  });
  list.querySelectorAll('.hs-sit-artifact-group').forEach((btn) => {
    const dirPath = btn.dataset.dirPath;
    if (dirPath) {
      const item = items.find((it) => it.path === dirPath);
      const key = btn.dataset.seriesKey;
      if (item) hsSituationTipBind(btn, item.note || item.ref);
      btn.onclick = () => {
        if (openSeries.delete(key)) { hsSituationPaintArtifacts(v); return; }
        openSeries.add(key);
        hsSituationLoadDir(v, dirPath, item && item.at);      // 每次展开都重新读,失败后再点一次即重试
        hsSituationPaintArtifacts(v);
      };
      // 展开期间目录有增删(修改时间变了),跟着更新。
      const row = v.artifactDirs.get(dirPath);
      if (item && row && openSeries.has(key) && row.at !== item.at) hsSituationLoadDir(v, dirPath, item.at);
      return;
    }
    btn.onclick = () => {
      const key = btn.dataset.seriesKey || '';
      const wrap = btn.closest('.hs-sit-artifact-series');
      if (!key || !wrap) return;
      const nextOpen = !wrap.classList.contains('open');
      wrap.classList.toggle('open', nextOpen);
      btn.setAttribute('aria-expanded', String(nextOpen));
      const arrow = btn.querySelector('.hs-sit-artifact-group-pill span');
      if (arrow) arrow.textContent = nextOpen ? '▾' : '▸';
      if (nextOpen) openSeries.add(key);
      else openSeries.delete(key);
      sec.classList.toggle('series-open', Boolean(list.querySelector('.hs-sit-artifact-series.open')));
    };
  });
  if (focusedKey) {
    [...list.querySelectorAll('.hs-sit-artifact-group')]
      .find((btn) => btn.dataset.seriesKey === focusedKey)?.focus({ preventScroll: true });
  }
}

async function hsSituationSyncArtifacts(v) {
  const list = v.el.querySelector('.hs-sit-artifact-list');
  if (!list) return;
  const domain = String(((v.situation || {}).domain) || '');
  // 后端把制品与项目放在同一条 situation 里,正常情况下不必再请求一次。
  // 单独那条接口留给两种情形:后端还没重启(payload 里没有这一项)、写入后就地刷新。
  if (Array.isArray((v.situation || {}).artifacts)) {
    v.artifacts = v.situation.artifacts;
    hsSituationPaintArtifacts(v);
    return;
  }
  if (!domain) {
    v.artifacts = [];
    hsSituationPaintArtifacts(v);
    return;
  }
  // 卡片可能在取数途中被切到另一个工作流:世代号对不上就丢弃,不把上一个的清单画上去。
  const gen = (v.artifactGen = (v.artifactGen || 0) + 1);
  try {
    const data = await api('/workbench/artifacts?domain=' + encodeURIComponent(domain), { timeout: 30000 });
    if (gen !== v.artifactGen || !list.isConnected) return;
    v.artifacts = (data && data.items) || [];
    hsSituationPaintArtifacts(v);
  } catch {
    if (gen !== v.artifactGen || !list.isConnected) return;
    list.innerHTML = '<div class="hs-sit-muted">制品暂不可用</div>';
    DeskI18n.bind(list.firstChild, 'sit.artifactsUnavailable');
    const count = v.el.querySelector('.hs-sit-artifact-count');
    if (count) count.hidden = true;
  }
}


// 侧栏只展示项目模型的「项目概况」，完整阅读仍打开全文；只读，不编辑、重建或注入对话。
async function hsSituationSyncMemory(v, force = false) {
  const host = v && v.el && v.el.querySelector('.hs-sit-memory-body');
  if (!host || !hsSituationVisible(v)) return;
  const domain = String(((v.situation || {}).domain) || '').split(':', 1)[0];
  const open = v.el.querySelector('.hs-sit-memory-open');
  const same = v.situationMemoryDomain === domain;
  // 全文入口不依赖概况加载：恢复折叠偏好的新页面也可直接完整阅读。
  if (!same || !open.onclick) {
    open.hidden = !domain;
    open.onclick = () => {
      if (typeof openWorkflowMemory === 'function') openWorkflowMemory({ id: domain });
    };
  }
  if (v.el.querySelector('.hs-sit-memory').classList.contains('collapsed')) return;
  if (same && v.situationMemoryBusy) return;
  // situation 会周期刷新；正文一分钟内复用，避免重复读取和重复登记访问。
  if (!force && same && Date.now() - (v.situationMemoryAt || 0) < 60000) return;
  const gen = v.situationMemoryGen = (v.situationMemoryGen || 0) + 1;
  v.situationMemoryDomain = domain;
  v.situationMemoryBusy = true;
  open.hidden = !domain;
  host.innerHTML = '<div class="hs-sit-muted"></div>';
  DeskI18n.bind(host.firstChild, 'common.loading');
  const current = () => gen === v.situationMemoryGen && host.isConnected
    && domain === String(((v.situation || {}).domain) || '').split(':', 1)[0];
  try {
    const result = domain ? await api('/workbench/project-memory?domain=' + encodeURIComponent(domain), { timeout: 30000 }) : {};
    if (!current()) return;
    const item = (result.items || [])[0];
    if (!item) {
      host.innerHTML = '<div class="hs-sit-muted"></div>';
      DeskI18n.bind(host.firstChild, 'sit.noMemory');
      open.hidden = true;
      if (result.failure) {
        // 整理失败和从未有过记忆是两回事：说明原因，并给出改选引擎的入口。
        DeskI18n.bind(host.firstChild, 'sit.memoryFailed', { detail: result.failure.detail || result.failure.reason });
        const go = document.createElement('button');
        go.type = 'button'; go.className = 'hs-sit-memory-retry';
        DeskI18n.bind(go, 'sit.memoryEngine');
        go.onclick = () => { _smActiveView = 'system-arrangements'; openSettings(); };
        host.appendChild(go);
      }
    } else {
      const text = await api('/workbench/memory?name=' + encodeURIComponent(item.path), { timeout: 30000 });
      if (!current()) return;
      host.innerHTML = projectMemoryBodyHtml(text, true);
      if (!host.innerHTML) {
        host.innerHTML = '<div class="hs-sit-muted"></div>';
        DeskI18n.bind(host.firstChild, 'sit.noMemoryOverview');
      }
      // 概况落后于流水或整理失败时说明一句；已追平时不加，避免常驻一行。
      const fresh = item.live && item.live.freshness;
      if (fresh && fresh.covered_ts && (fresh.state !== 'caught_up' || fresh.processing === 'failed')) {
        const note = document.createElement('div');
        note.className = 'hs-sit-muted hs-sit-memory-fresh';
        note.textContent = projectMemoryMetaText(item, item.live);
        host.appendChild(note);
      }
      host.scrollTop = 0;
    }
    v.situationMemoryAt = Date.now();
  } catch {
    if (!current()) return;
    host.innerHTML = '<button type="button" class="hs-sit-memory-retry"></button>';
    DeskI18n.bind(host.firstChild, 'sit.memoryUnavailable');
    host.firstChild.onclick = () => hsSituationSyncMemory(v, true);
    v.situationMemoryAt = Date.now();
  } finally {
    if (gen === v.situationMemoryGen) v.situationMemoryBusy = false;
  }
}

async function hsSituationSync(v, force = false) {
  if (!v || !v.el || !v.el.querySelector('.hs-sit')) return;
  // 收起时不取。任务独立加载，不等项目 Git 探测或制品请求完成。
  if (!force && !hsSituationVisible(v)) return;
  hsTasksSync(v);
  hsSituationArrangementsSync(v);
  if (v.situationBusy) return;
  v.situationBusy = true;
  try {
    let data = null;
    try {
      data = await api('/session/' + encodeURIComponent(v.sid) + '/situation', { timeout: 30000 });
    } catch {
      // 前端资源可热更新，后端接口要等进程重启。两者短暂跨版本时不能让卡片整块失效：
      // 用已经存在的只读接口拼回项目；Recap 仍只认新接口的会话级记录，
      // 绝不从工作流 journal 的标题猜归属。制品另有自己的接口，由 paint 单独去取。
      const sessions = await api('/session', { timeout: 30000 });
      const row = (sessions || []).find((item) => item && item.id === v.sid) || {};
      const refs = Array.isArray(row.refs) ? row.refs.filter(Boolean) : [];
      let domain = String(row.domain || '');
      if ((!domain || domain === '_desktop') && refs.length) domain = String(refs[refs.length - 1]);
      const workspace = (domain || '_desktop').split(':', 1)[0] || '_desktop';
      let projects = [];
      try {
        const result = await api('/workbench/domains/' + encodeURIComponent(workspace) + '/repos',
                                 { timeout: 30000 });
        projects = (result && result.repos) || [];
      } catch {}
      data = { domain: workspace, projects, recap: null };
    }
    if (v.el.isConnected) hsSituationPaint(v, data);
  } catch {
    const list = v.el.querySelector('.hs-sit-project-list');
    if (list) list.innerHTML = '<div class="hs-sit-muted">信息暂不可用</div>';
    const artifacts = v.el.querySelector('.hs-sit-artifact-list');
    if (artifacts) artifacts.innerHTML = '<div class="hs-sit-muted">信息暂不可用</div>';
  } finally {
    v.situationBusy = false;
  }
}

function hsSituationWire(v) {
  const el = v.el;
  if (!el.querySelector('.hs-sit')) return;
  hsSituationI18n(el);
  hsTasksWire(v);
  hsSituationArrangementsWire(v);
  el.classList.toggle('hs-sit-open', hsSituationPrefOpen());
  const projects = el.querySelector('.hs-sit-projects');
  const projectAdd = el.querySelector('.hs-sit-project-add');
  hsSituationTipBind(projectAdd, DeskI18n.t('sit.addProject'));
  projectAdd.onclick = async () => {
    const domain = String(((v.situation || {}).domain) || '');
    if (!domain || typeof _wfRepoPick !== 'function') return;
    projectAdd.disabled = true;
    try {
      // 复用工作流页的系统目录选择器与新增接口；完成后重读卡片自己的项目清单。
      await _wfRepoPick(null, domain);
      await hsSituationSync(v);
    } finally {
      if (projectAdd.isConnected) projectAdd.disabled = !((v.situation || {}).domain);
    }
  };
  el.querySelector('.hs-sit-project-more').onclick = () => {
    const open = projects.classList.toggle('open');
    DeskI18n.bind(el.querySelector('.hs-sit-project-more'), open ? 'common.less' : 'sit.moreProjects',
      { count: ((v.situation || {}).projects || []).length });
  };
  const memory = el.querySelector('.hs-sit-memory');
  hsSituationApplyMemoryFold(el, hsSituationMemoryFolded());
  el.querySelector('.hs-sit-memory-head').onclick = () => {
    hsSituationFoldMemory(v, !memory.classList.contains('collapsed'));
  };
  const artifacts = el.querySelector('.hs-sit-artifacts');
  el.querySelector('.hs-sit-artifact-head').onclick = () => {
    hsSituationFoldArtifacts(v, !artifacts.classList.contains('collapsed'));
  };
  const artifactFilter = el.querySelector('.hs-sit-artifact-filter');
  const artifactClear = el.querySelector('.hs-sit-artifact-clear');
  if (artifactFilter) {
    artifactFilter.oninput = () => {
      v.artifactQuery = artifactFilter.value;
      if (artifactClear) artifactClear.hidden = !artifactFilter.value;
      hsSituationPaintArtifacts(v);
    };
    artifactFilter.onkeydown = (ev) => {
      if (ev.key === 'Escape' && artifactFilter.value) {
        ev.stopPropagation();
        artifactFilter.value = '';
        v.artifactQuery = '';
        if (artifactClear) artifactClear.hidden = true;
        hsSituationPaintArtifacts(v);
      }
    };
  }
  if (artifactClear) {
    artifactClear.onclick = () => {
      if (artifactFilter) {
        artifactFilter.value = '';
        artifactFilter.focus();
      }
      v.artifactQuery = '';
      artifactClear.hidden = true;
      hsSituationPaintArtifacts(v);
    };
  }
  el.querySelector('.hs-sit-artifact-more').onclick = () => {
    const open = artifacts.classList.toggle('open');
    DeskI18n.bind(el.querySelector('.hs-sit-artifact-more'), open ? 'common.less' : 'sit.moreArtifacts',
      { count: (v.artifacts || []).length });
  };
  el.querySelector('.hs-sit-changes').onclick = () => {
    const row = el.querySelector('.hs-sit-changes');
    if (row._turn) {
      row._turn._rvOpts = { title: '会话变更', session: true };
      hsRvOpen(v, row._turn, '');
    }
  };
  const observer = new MutationObserver(() => {
    if (v.situationPaintRaf) return;
    v.situationPaintRaf = requestAnimationFrame(() => {
      v.situationPaintRaf = 0;
      hsSituationPaintChanges(v);
    });
  });
  observer.observe(v.stream, { childList: true, subtree: true });
  v.situationObserver = observer;
  // 盖住的页不在这里取:建页时每一页都经过这里,九页刷新就是九条 situation,而每条
  // 要为工作流里的每个项目起一次 git 子进程。露面时 hsShown 会取(2026-09-05)。
  if (typeof hsHidden !== "function" || !hsHidden(v)) hsSituationSync(v);
}

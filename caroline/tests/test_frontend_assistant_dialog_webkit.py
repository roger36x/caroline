"""Redesigned assistant create/edit modal verified in isolated native WebKit."""
import pytest

from frontend_context_webkit import ROOT, pytestmark as native_webkit, webkit  # noqa: F401


@pytest.mark.desktop
@native_webkit
@pytest.mark.parametrize('theme', ['dark', 'light'])
def test_assistant_dialog_layout_copy_validation_and_frosted_primary(webkit, theme):
    core = (ROOT / 'frontend/app-core.js').read_text(encoding='utf-8')
    close_icon = next(line for line in core.splitlines() if 'data-desk-icon=\\"ICONS.close\\"' in line)
    webkit(
        '',
        '\n'.join([
            'const ICONS = {' + close_icon + '};',
            (ROOT / 'frontend/app-assistants.js').read_text(encoding='utf-8'),
            r'''
const $ = s => document.querySelector(s);
const escapeHtml = s => String(s).replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('"', '&quot;');
const domains = [];
const engineInfo = { available: { claude: true, pi: true, agy: true, codex: true } };
let submitted = null, opened = null, reloaded = 0;
let switches = [], switchError = '', notices = [], editSession = 'adp_existing', editEngine = 'pi';
const api = async (path, opts) => {
  if (!opts && path.endsWith('/assistant')) {
    return {
      id: 'as-edit', name: '周报与纪要',
      role: '第一行\n第二行\n第三行\n第四行\n第五行\n第六行\n第七行\n第八行',
      engine: editEngine, session: editSession,
    };
  }
  if (opts.method === 'PUT') {
    switches.push({ path, body: JSON.parse(opts.body) });
    if (switchError) throw Error(switchError);
    return { ok: true };
  }
  submitted = { path, body: JSON.parse(opts.body) };
  return { ok: true };
};
const reloadDomains = async () => { reloaded++; };
openAssistantById = async (id) => { opened = id; };
refreshAssistantSessionTitle = () => {};
const _deskNotice = (message) => { notices.push(message); };

async function run() {
  await openAssistantDialog();
  const modal = $('.asst-modal[open]');
  if (!modal) throw Error('create dialog did not open');
  const title = modal.querySelector('#asst-dialog-title');
  const name = modal.querySelector('.asst-name-input[name="name"]');
  const roleLabel = modal.querySelector('.asst-role-label');
  const role = modal.querySelector('.asst-role-editor textarea[name="role"]');
  const engine = modal.querySelector('.asst-engine select[name="engine"]');
  const submit = modal.querySelector('.asst-actions .arr-primary');
  if (!name || !role || !engine || !submit) throw Error('missing redesigned controls');
  if (title.textContent !== '新建助理') throw Error('unexpected create title: ' + title.textContent);
  if (name.placeholder !== '助理名称' || name.getAttribute('aria-label') !== '名称')
    throw Error('unexpected name placeholder or aria-label');
  if (roleLabel.textContent !== '角色说明' || role.placeholder !== '写下它的分工和回复风格，可留空')
    throw Error('unexpected role copy');
  if (modal.querySelector('.asst-hint')) throw Error('create dialog should not show edit-only engine hint');

  const modalStyle = getComputedStyle(modal);
  const titleStyle = getComputedStyle(title);
  const nameStyle = getComputedStyle(name);
  const roleStyle = getComputedStyle(role);
  const submitStyle = getComputedStyle(submit);
  if (modalStyle.borderTopLeftRadius !== '18px') throw Error('modal radius: ' + modalStyle.borderTopLeftRadius);
  if (titleStyle.fontSize !== '14px') throw Error('title size: ' + titleStyle.fontSize);
  if (nameStyle.borderTopWidth !== '0px' || nameStyle.borderBottomWidth !== '1px' || nameStyle.borderBottomLeftRadius !== '0px')
    throw Error('name input should use single bottom hairline');
  if (roleStyle.resize !== 'none') throw Error('role textarea should hide resize grip');

  const isLight = document.documentElement.dataset.theme === 'light';
  if (isLight && !/rgba\(0,\s*0,\s*0,\s*0\)/.test(submitStyle.boxShadow))
    throw Error('light frosted primary should have no visible border ring: ' + submitStyle.boxShadow);
  if (!isLight && submitStyle.boxShadow === 'none')
    throw Error('dark frosted primary should keep subtle ring');

  // Empty submit triggers inline validation and aria-invalid; typing clears it.
  submit.click();
  await Promise.resolve();
  const err = modal.querySelector('.asst-err');
  if (err.hidden || err.textContent !== '请先填写名称' || name.getAttribute('aria-invalid') !== 'true')
    throw Error('empty submit validation failed');
  name.value = '产品评审';
  name.dispatchEvent(new Event('input', { bubbles: true }));
  if (!err.hidden || name.hasAttribute('aria-invalid')) throw Error('input did not clear validation error');

  // Cmd+Enter submits form.
  role.value = '直接指出方案漏洞';
  role.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', metaKey: true, bubbles: true, cancelable: true }));
  await new Promise(r => setTimeout(r, 20));
  if (!submitted || submitted.body.name !== '产品评审' || submitted.body.role !== '直接指出方案漏洞' || !opened || !reloaded)
    throw Error('Cmd+Enter submit did not complete: ' + JSON.stringify({ submitted, opened, reloaded }));
  if ($('.asst-modal[open]')) throw Error('dialog stayed open after create');

  // Edit mode shows linked engine hint and auto-grows multiline role within bounds.
  await openAssistantDialog('as-edit');
  const editModal = $('.asst-modal[open]');
  if (!editModal) throw Error('edit dialog did not open');
  const editRole = editModal.querySelector('textarea[name="role"]');
  const editHint = editModal.querySelector('#asst-engine-hint');
  if (!editHint || editHint.textContent !== '修改后，当前对话从下一轮起使用新引擎')
    throw Error('edit engine hint missing or wrong');
  const h = parseFloat(getComputedStyle(editRole).height);
  if (h < 128 || h > 240) throw Error('auto-grow height out of bounds: ' + h);
  editModal.close();
  if (switches.length) throw Error('creating or viewing must not switch an engine');

  // 助理只有一段长期对话：改默认引擎要带着它一起换，其余编辑不碰会话。
  const save = async (change) => {
    switches = []; notices = []; submitted = null;
    await openAssistantDialog('as-edit');
    const dialog = $('.asst-modal[open]');
    change(dialog.querySelector('form').elements);
    dialog.querySelector('form').requestSubmit();
    await new Promise(r => setTimeout(r, 20));
    if ($('.asst-modal[open]')) throw Error('dialog stayed open after save');
    if (!submitted) throw Error('assistant settings were not saved');
  };
  await save((el) => { el.name.value = '新名称'; el.role.value = '新说明'; });
  if (switches.length) throw Error('name or role edit switched the engine');

  await save((el) => { el.engine.value = 'codex'; });
  if (switches.length !== 1 || switches[0].path !== '/session/adp_existing/engine'
      || switches[0].body.engine !== 'codex' || submitted.body.engine !== 'codex' || notices.length)
    throw Error('engine edit did not switch the conversation: ' + JSON.stringify({ switches, notices }));

  switchError = 'HTTP 409: 会话正忙';
  const before = reloaded;
  await save((el) => { el.engine.value = 'codex'; });
  if (notices.length !== 1 || !notices[0].startsWith('默认引擎已保存，但当前对话没有切换')
      || !notices[0].endsWith('会话正忙') || notices[0].includes('HTTP') || reloaded !== before + 1)
    throw Error('switch failure was not reported: ' + JSON.stringify(notices));
  switchError = '';

  editEngine = '';   // 没存过引擎的老助理：下拉显示首项，不算用户修改
  await save((el) => { el.name.value = '老助理'; });
  if (switches.length) throw Error('unset engine was treated as a change');

  editEngine = 'pi'; editSession = '';
  await save((el) => { el.engine.value = 'codex'; });
  if (switches.length || notices.length) throw Error('assistant without a conversation tried to switch');
}
''',
        ]),
        900,
        700,
        theme,
    )

"""连续执行的纯逻辑：步骤校验、目标匹配和风险判断。不访问数据库，也不执行动作。

用户对整组步骤确认一次。被确认的是“在这个站点上，对叫这个名字的元素做这件事”，
所以每一步都要写明角色与名称；执行前用当时的页面重新匹配，找不到或不唯一就停。

风险判断只会让步骤多一次单独确认，不会放行未列出的动作。页面上的名称由网站提供，
不能证明按钮的真实作用，因此按钮只认一小份明确的名称，其余一律单独确认。
"""
import re
from urllib.parse import urlsplit

MIN_STEPS, MAX_STEPS = 2, 8
POINTER = {'click', 'check', 'uncheck', 'hover'}
INPUT = {'fill', 'select', 'type'}
ACTIONS = POINTER | INPUT | {'press'}
STEP_KEYS = {'action', 'target', 'value', 'key', 'expect'}
TARGET_KEYS = {'role', 'name', 'node_id'}
EXPECT_KEYS = {'text', 'selector', 'locator', 'state', 'value', 'values', 'url', 'url_mode',
               'network_idle', 'timeout_ms'}
OBSERVABLE = ('text', 'selector', 'locator', 'url', 'network_idle')
SAFE_KEYS = {'Escape', 'Tab', 'ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight', 'PageUp', 'PageDown',
             'Home', 'End'}
MAX_TEXT = 2000

# 只切换视图或选中表单项，本身不提交。switch 常常一拨就生效，不在其中。
VIEW_ROLES = {'tab'}
CHOICE_ROLES = {'option', 'radio', 'checkbox', 'treeitem', 'combobox', 'textbox', 'searchbox', 'listbox'}
SEARCH_NAMES = {'搜索', '查询', '检索', 'search', 'query'}
SAFE_BUTTONS = SEARCH_NAMES | {
    '筛选', '展开', '收起', '展开更多', '更多', '查看', '查看详情', '详情', '查看更多', '编辑', '取消', '返回',
    '上一页', '下一页', '上一步', '下一步', '刷新',
    'filter', 'expand', 'collapse', 'more', 'show more', 'view', 'view details', 'details', 'edit',
    'cancel', 'back', 'previous', 'next', 'refresh'}
RISK_WORDS = re.compile(
    '提交|删除|移除|清空|发布|上线|下线|部署|支付|付款|购买|下单|转账|确认|确定|保存|发送|审批|通过|拒绝|驳回|同意|'
    '启用|禁用|开启|关闭|停用|重启|启动|停止|终止|回滚|扩容|缩容|合并|授权|注销|退出|重置|创建|新建|申请|应用|执行|运行|'
    '绑定|解绑|导入|上传|取消.|'
    r'\b(submit|delete|remove|clear|publish|deploy|release|pay|buy|purchase|order|transfer|confirm|ok|yes|save|'
    r'send|approve|reject|agree|accept|enable|disable|start|stop|restart|terminate|kill|rollback|scale|merge|'
    r'authorize|log ?out|sign ?out|reset|create|add|apply|execute|run|bind|unbind|import|upload)\b', re.I)


class PlanError(ValueError):
    """步骤本身不合法，提交时就拒绝。"""


class PlanStop(Exception):
    """执行前核对不通过。code 给助理，已完成的步骤不重做。"""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


def _text(value):
    return re.sub(r'\s+', ' ', str(value or '')).strip()


def origin(url):
    try:
        parts = urlsplit(str(url or ''))
        port = parts.port or {'http': 80, 'https': 443}.get(parts.scheme)
    except ValueError:
        return ''
    return f'{parts.scheme}://{parts.hostname}:{port}' if parts.scheme in ('http', 'https') and parts.hostname else ''


def validate(steps):
    """返回规整后的步骤；不合法时抛 PlanError，错误里写明是第几步。"""
    if not isinstance(steps, list) or not MIN_STEPS <= len(steps) <= MAX_STEPS:
        raise PlanError(f'steps 须为 {MIN_STEPS} 到 {MAX_STEPS} 步')
    out = []
    for number, raw in enumerate(steps, 1):
        def bad(reason):
            raise PlanError(f'第 {number} 步：{reason}')
        if not isinstance(raw, dict) or set(raw) - STEP_KEYS:
            bad('只接受 ' + '、'.join(sorted(STEP_KEYS)))
        action, target, expect = raw.get('action'), raw.get('target'), raw.get('expect')
        if action not in ACTIONS:
            bad('不支持的动作；打开、跳转、关闭、拖动和坐标点击请单独执行')
        if not isinstance(target, dict) or set(target) - TARGET_KEYS or not all(
                isinstance(value, str) for value in target.values()):
            bad('target 只接受 role、name 和可选的 node_id')
        target = {'role': _text(target.get('role')).lower(), 'name': _text(target.get('name')),
                  'node_id': _text(target.get('node_id'))}
        if not target['role'] or not target['name']:
            bad('target 必须写明 role 和 name，用户要看着它们确认')
        step = {'action': action, 'target': {key: value for key, value in target.items() if value}}
        if action in INPUT:
            if not isinstance(raw.get('value'), str) or len(raw['value']) > MAX_TEXT:
                bad(f'须提供 value，最多 {MAX_TEXT} 字')
            step['value'] = raw['value']
        elif 'value' in raw:
            bad('这个动作不接受 value')
        if action == 'press':
            if raw.get('key') != 'Enter' and raw.get('key') not in SAFE_KEYS:
                bad('key 只支持 Enter、Escape、Tab、方向键和翻页键')
            step['key'] = raw['key']
        elif 'key' in raw:
            bad('这个动作不接受 key')
        if expect is not None:
            if not isinstance(expect, dict) or set(expect) - EXPECT_KEYS or not any(
                    expect.get(key) for key in OBSERVABLE):
                bad('expect 须是可观察的结果，例如 text、locator 或 url')
            step['expect'] = expect
        elif action in ('click', 'press'):
            bad('点击和按键必须写 expect，说明做完应该看到什么')
        out.append(step)
    return out


def match(step, document, started_origin):
    """在最新页面里找到这一步的目标节点；不能确定就停，不猜。"""
    if not started_origin or origin(document.get('url')) != started_origin:
        raise PlanStop('origin_changed')
    target = step['target']
    nodes = [node for node in document.get('nodes') or [] if isinstance(node, dict)
             and node.get('visible') and _text(node.get('role')).lower() == target['role']
             and _text(node.get('name')) == target['name']]
    if target.get('node_id'):
        # 编号对应的元素还在、名称也没变，才用它消除同名歧义。
        nodes = [node for node in nodes if node.get('node_id') == target['node_id']]
    elif document.get('truncated'):
        raise PlanStop('page_too_large')        # 没读全就不能证明唯一
    if not nodes:
        raise PlanStop('target_not_found')
    if len(nodes) > 1:
        raise PlanStop('target_ambiguous')
    node = nodes[0]
    if node.get('sensitive') or node.get('needs_user'):
        raise PlanStop('needs_user')
    if (node.get('states') or {}).get('disabled') in (True, 'true'):
        raise PlanStop('target_disabled')
    return node


def expected_confirmation(step, page_url):
    """只凭写明的角色与名称预判，用来在确认卡片上提前标出；执行时仍以当时的页面为准。"""
    return bool(needs_confirmation(step, {**step['target'], 'href': page_url}, page_url))


def needs_confirmation(step, node, page_url):
    """这一步为什么要单独确认；空串表示已由整组确认覆盖。"""
    action = step['action']
    if action == 'press':
        return 'may_submit' if step['key'] == 'Enter' else ''
    if action not in POINTER or action == 'hover':
        return ''
    role, name = _text(node.get('role')).lower(), _text(node.get('name')).lower()
    kind = _text(node.get('type')).lower()
    if kind in ('submit', 'image') and name not in SEARCH_NAMES:
        return 'submits_form'
    if role in VIEW_ROLES:
        return ''
    if role == 'button':
        return '' if name in SAFE_BUTTONS else 'sensitive_name' if RISK_WORDS.search(name) else 'uncertain'
    if RISK_WORDS.search(name):
        return 'sensitive_name'
    if role == 'link':
        # 没有地址的“链接”等同按钮；去别的站点也要让用户知道。
        return '' if origin(node.get('href')) and origin(node.get('href')) == origin(page_url) else 'uncertain'
    return '' if role in CHOICE_ROLES else 'uncertain'

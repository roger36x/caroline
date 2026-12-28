"""Shepherd owns the journal and dispatch fence. Freehand owns the model/tool loop."""
import hashlib
import os
import re
import uuid

from engines.freehand import host_command, host_env
from .context_fallback import native_items, text_receipt
from .freehand_codec import CODEC_VERSION, TOOLS
from .freehand_pi import bridge_env
from .store import Conflict


def payload(connector, checkpoint, rounds, opts, system, text, *, images=(), compact=False, readonly=False):
    native = (checkpoint or {}).get('payload', {}).get('native') or []
    fallback = text_receipt(checkpoint)
    prefix = [] if fallback else native_items(checkpoint)
    suffix = list(native['items']) if fallback else []
    if not isinstance(prefix, list) or any(not isinstance(item, dict) for item in prefix):
        raise Conflict('Freehand 工作上下文格式无效')
    for row in rounds:
        suffix.extend(connector.encode(row))
    pi = opts.get('_freehand_pi')
    if pi and images and 'image' not in pi['input']:
        raise Conflict('所选 Pi 模型不支持图片，请切换模型或移除图片')
    # The host and its working directory are disposable. Cache affinity belongs
    # to the verified binding, not the turn, model catalogue or GUI settings.
    session_id = None
    if pi:
        purpose = 'recap' if readonly else 'compact' if compact else 'chat'
        session_id = str(uuid.uuid5(uuid.UUID(connector.native_session_id),
                                    f"freehand:{purpose}:{opts['model']}"))
    return {'model': opts['model'], 'effort': opts.get('effort') or '', 'pi': pi,
            'pi_session_id': session_id,
            'route': opts['_freehand_route'], 'system': system, 'text': text,
            'images': [image['data'] for image in images], 'prefix': prefix, 'suffix': suffix,
            'summary': native.get('summary') if isinstance(native, dict) else None,
            'fallback': (fallback or {}).get('checkpoint_id'), 'compact': compact,
            'readonly': readonly, 'threshold': int(opts.get('autocompact') or 0)}


def check_ready(frame, bootstrap, receipt):
    if frame.get('type') == 'blocked' and bootstrap.get('pi'):
        raise Conflict('Pi 模型、登录或服务配置不可用，请检查 Pi 并刷新模型列表，未派发')
    if frame.get('type') == 'blocked' and frame.get('reason') == 'auth':
        raise Conflict('Freehand 未登录，请在本机运行 freehand login')
    if frame.get('type') == 'blocked':
        raise Conflict('Freehand 模型或服务配置已改变，请刷新后重试')
    if (frame.get('type') != 'ready' or frame.get('receipt') != receipt
            or frame.get('system') != hashlib.sha256(bootstrap['system'].encode()).hexdigest()
            or frame.get('history', -1) < len(bootstrap['prefix'])):
        raise Conflict('Freehand 原生宿主或上下文回读校验失败，未派发')


def recap(ad, connector, sid, run, snap):
    """Run a throwaway read-only view; no coordinator dispatch or writeback."""
    import json
    from pathlib import Path
    import tempfile
    from engine_adapters.recap import RECAP_TIMEOUT, _engine_env, recap_prompt
    from .context_budget import estimate_context_tokens
    from .runner_process import NativeProcess
    worker = ad._worker('freehand')
    opts = worker.execution_options(dict(snap.get('opts') or {}))
    system = worker._turn_system_prompt(opts) + '\nRead-only summary. Do not call tools.'
    text = recap_prompt(snap)
    _, checkpoint, rounds = connector.context({**opts, '_settled_view': True, '_journal_home': None, '_context_admission': True,
        '_require_context_budget': bool(opts['_context_window']),
        '_current_tokens': estimate_context_tokens({'system': system, 'input': text}) + opts['_freehand_overhead']},
        read_only=True, cancelled=run.cancelled.is_set)
    if run.cancelled.is_set() or not ad._recap_context_ready(sid, snap):
        return ''
    data = payload(connector, checkpoint, rounds, opts, system, text, readonly=True)
    with tempfile.TemporaryDirectory(prefix='shepherd-freehand-recap-') as tmp:
        path = Path(tmp) / 'context.json'
        path.write_text(json.dumps(data), encoding='utf-8')
        env = _engine_env(worker, opts)
        proc = NativeProcess(host_command(connector.binary) + [str(path)], cwd=connector.native_cwd,
            env=bridge_env(host_env(env), env, data), timeout=RECAP_TIMEOUT, hard_timeout=RECAP_TIMEOUT,
            cancel_frame={'type': 'cancel'}, on_process=run.bind,
            on_timeout=lambda: run.mark_expired('Freehand recap timeout'))
        try:
            stream = proc.events()
            check_ready(next(stream, {}), data, text_receipt(checkpoint))
            if run.cancelled.is_set() or not ad._recap_context_ready(sid, snap):
                return ''
            run.mark_prepared()
            proc.send({'type': 'dispatch'})
            terminal = None
            for event in stream:
                if terminal is not None or event.get('type') not in ('delta','thinking','start','end','compaction','terminal'):
                    raise Conflict('Freehand 摘要支线协议异常')
                if event['type'] == 'terminal':
                    terminal = event
            if run.cancelled.is_set():
                return ''
            if not terminal or terminal.get('status') != 'replied':
                raise Conflict('Freehand 摘要支线未完成')
            return terminal['text']
        finally:
            run.unbind(proc.proc)
            proc.close()


# Same best-effort shell operand checks as pi_gate.ts. A permission mode is
# not a sandbox, and never turns off the managed memory / archive gates.
_SHELL_WRITE = re.compile(
    r"(?:>>?|\btee\b|\bsed\b[^|;&\n]*?-[a-z]*i[a-z]*|\bcp\b|\bmv\b|\bdd\b[^|;&\n]*?\bof=)"
    r"[\s=]*([\"']?)([^\s\"';|&>()]+)\1")
_STDIN = re.compile(r"<\s*([\"']?)([^\s\"';|&<>()]+)\1")
_KN_CACHE = {'cache', 'deepwiki', 'alert-rules', 'coverage', '__pycache__', 'temp', 'staging'}
_KN_INDEX = {'INDEX.md', 'KB-INDEX.md', 'index.md', 'README.md', 'access-gaps.md'}


def _protected_write(path, cwd):
    from memory_engine import gate
    full = os.path.abspath(os.path.join(cwd, os.path.expanduser(path)))
    for candidate in (full, os.path.realpath(full)):
        candidate = candidate.replace('\\', '/')
        if gate.blocked(candidate) or gate.JOURNAL_BLOCK.search(candidate):
            return True
        if '/knowledge/' in candidate and '/imports/' not in candidate:
            parts = candidate.split('/knowledge/', 1)[1].split('/')
            if (parts[-1].endswith('.md') and parts[-1] not in _KN_INDEX
                    and not any(p in _KN_CACHE or p.startswith('.') for p in parts[:-1])):
                return True
    return False


def protected_tool(name, args, cwd):
    from memory_engine import gate
    if name != 'bash':
        path = args.get('file_path')
        return (not isinstance(path, str) or not path or '\x00' in path
                or _protected_write(path, cwd) or gate.snapshot_blocked_target(path, cwd))
    command = args.get('command')
    if not isinstance(command, str) or not command.strip() or '\x00' in command:
        return True
    if any(_protected_write(m[2], cwd) for m in _SHELL_WRITE.finditer(command)):
        return True
    reads = gate.shell_read_operands(command) + [m[2] for m in _STDIN.finditer(command)]
    return (any(gate.snapshot_blocked_target(path, cwd) for path in reads)
            or any(gate.archive_bulk_blocked_target(path, cwd)
                   for path in gate.shell_read_operands(command, bulk=True)))


def approve_tool(runner, pending, event):
    name, args = pending['name'], pending['args']
    if (name not in TOOLS or event.get('name') != name or event.get('call') != pending['call']
            or event.get('args') != args or not event.get('request')):
        raise Conflict('Freehand 审批请求与工具参数不符')
    if (runner.cancelled.is_set() or runner.operation == 'compact'
            or protected_tool(name, args, runner.connector.native_cwd)):
        return False
    mode = runner.options.get('mode')
    if mode == 'bypassPermissions' or (mode == 'acceptEdits' and name in ('edit', 'write')):
        return True
    if not runner.on_permission:
        return False
    tool_input = {'command': args['command']} if name == 'bash' else dict(args)
    title = 'Freehand 请求执行命令' if name == 'bash' else 'Freehand 请求修改文件'
    answer = runner.on_permission({'id': 'fh_'+uuid.uuid4().hex, 'tool': name.capitalize(),
        'input': dict(tool_input), 'title': title}) or {}
    return (answer.get('allow') is True and not runner.cancelled.is_set()
            and answer.get('updatedInput') in (None, tool_input))


def run_freehand(runner, prompt, rounds, checkpoint, dispatch, locate):
    connector = runner.connector
    frame = runner.user_frame or {}
    compact = runner.operation == 'compact'
    opts, source, model_env = runner.options, runner.env, None
    managed = getattr(runner, 'managed_dispatch', None)
    if managed is not None:
        from .freehand_pi import managed_spec, fingerprint
        managed.verify(runner.binding)
        spec = managed_spec(managed, runner.directory)
        opts = {**opts, 'model':'pi/' + spec['model'], '_freehand_pi':spec,
                '_freehand_route':fingerprint(spec)}
        source = runner.freehand_turn_env
        model_env = managed.environment(spec['dir'])
    data = payload(connector, checkpoint, rounds, opts, runner.system_text,
                   prompt, images=frame.get('images') or [], compact=compact)
    data['roots'] = list(runner.runtime_roots or [])
    if managed is not None and not managed.allow_tools:
        data['readonly'] = True
    try:
        command = host_command(connector.binary)
    except OSError as exc:
        raise Conflict('找不到 Freehand 的 Python 环境，请用 uv tool install --force freehand-ai 安装') from exc
    process = runner._native_process(command + [runner._payload(data)], {'type': 'cancel'},
                                     env=bridge_env(host_env(source, turn=True), model_env or source, data))
    def archive(**values):
        connector.archive.append(runner.binding, runner.round_id, {'type': 'runtime', **values})
    try:
        if managed is not None:
            process.send({'type':'provider_auth', 'value':model_env.pop('CAROLINE_MODEL_ACCESS')})
        stream = process.events()
        check_ready(next(stream, {}), data, runner.fallback_receipt)
        if managed is not None:
            managed.verify(runner.binding)
        if runner.cancelled.is_set():
            raise Conflict('Freehand 派发前已取消')
        dispatch(process=process.proc)
        if locate:
            locate({'turn_id': runner.round_id})
        if compact:
            archive(operation='compact', freehand_phase='requested')
        process.send({'type': 'dispatch'})
        pending = terminal = None
        decision_sent = False
        for event in stream:
            kind = event.get('type')
            if terminal is not None:
                raise Conflict('Freehand 终态后仍有事件')
            if kind == 'permission':
                if not pending or decision_sent:
                    raise Conflict('Freehand 审批请求与工具参数不符')
                decision_sent = True
                allow = approve_tool(runner, pending, event)
                if not runner.cancelled.is_set():
                    process.send({'type': 'decision', 'request': event['request'], 'allow': allow})
            elif kind == 'start':
                if (pending or not event.get('call') or event.get('name') not in TOOLS
                        or not isinstance(event.get('args'), dict)):
                    raise Conflict('Freehand 未知工具请求')
                pending, decision_sent = event, False
                runner._capture('freehand_entry', [event])
                runner.on_event(event)
            elif kind == 'end':
                if not pending or event.get('call') != pending['call'] or not isinstance(event.get('output'), str):
                    raise Conflict('Freehand 工具回执不匹配')
                pending = None
                runner._capture('freehand_entry', [event])
                runner.on_event(event)
            elif kind in ('delta', 'thinking') and isinstance(event.get('text'), str):
                runner.on_event(event)
            elif kind == 'compaction':
                archive(freehand_compaction=event['phase'])
                runner.on_event(event)
            elif kind == 'terminal':
                terminal = event
            else:
                raise Conflict('Freehand 未确认执行结果，不重发')
        if not terminal:
            raise Conflict('Freehand 缺少终态，不重发')
        status = terminal.get('status')
        usage = terminal.get('usage') or {}
        archive(freehand_terminal=status, usage=usage, **({'operation': 'compact'} if compact else {}))
        if status == 'interrupted':
            return 'interrupted_confirmed'
        if status in ('error', 'pi_provider', 'pi_bridge', 'not_compacted', 'context_full', 'stopped_usage_limit',
                      'stopped_max_turns', 'stopped_refusal'):
            runner.on_event({'type': 'failure', 'status': status})
            return 'failed_recoverable'
        items = terminal.get('items')
        text = terminal.get('text')
        if (pending or status != ('compacted' if compact else 'replied')
                or not isinstance(items, list) or not items or any(not isinstance(x, dict) for x in items)
                or (not compact and (not isinstance(text, str) or not text.strip()))):
            raise Conflict('Freehand 回合或检查点不完整，不重发')
        if not compact:
            runner._capture('freehand_entry', [{'type': 'answer', 'text': text}])
        else:
            archive(operation='compact', terminal_evidence={'status': 'completed', 'stop_reason': status})
        runner.checkpoint = {'format': CODEC_VERSION, 'items': items, 'summary': terminal.get('summary')}
        runner.on_event({'type': 'answer', 'text': text, 'usage': usage, 'model': data['model']})
        return 'completed'
    finally:
        process.close()
        runner.process = None

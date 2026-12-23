"""One disposable Freehand Python runtime. Invoked with -I, never imported by the GUI."""
import base64
import hashlib
import json
import os
from pathlib import Path
import queue
import sys
import threading
import uuid


def emit(kind, **fields):
    print(json.dumps({'type': kind, **fields}, ensure_ascii=True, allow_nan=False), flush=True)


def sha(value):
    return hashlib.sha256(value.encode()).hexdigest()


def route(cfg):
    return sha(json.dumps([cfg.get(k) for k in ('provider', 'api_base', 'connection_id', 'auth')]))


def config(model='', effort=''):
    overrides = {k: v for k, v in [('model', model), ('reasoning_effort', effort)] if v}
    return session.new_config(Path.cwd(), interactive=True, overrides=overrides)


def probe():
    cfg = config()
    default = cfg['model']
    from freehand.connections import saved_models
    # The global metadata cache mixes providers. Never offer it as an entitlement list.
    choices = [default, *(saved_models(cfg) or [])]
    models = []
    for name in dict.fromkeys(choices):
        if not isinstance(name, str) or not name or len(name) > 180:
            continue
        entry = config(name)
        models.append({'id': name, 'label': name, 'default': name == default,
                       'provider': entry['provider'], 'route': route(entry),
                       'contextWindow': entry.get('context_window') or 0,
                       'defaultEffort': entry.get('reasoning_effort') or '',
                       'efforts': [{'id': x, 'label': x} for x in session.model_efforts(entry)]})
    from freehand.runtime import progress
    # Reserve path expansion, tool declarations and Freehand's native system text.
    framing = session.PROMPT.read_text(encoding='utf-8') + progress.PROMPT
    emit('catalog', models=models, ready=session.credentials_problem(cfg) is None,
         native_overhead=(len(framing.encode()) + 2) // 3 + 1024)


def sibling(name):
    # -I excludes the workdir and our module directory. Only load fixed siblings.
    import importlib.util
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def one_turn(path):
    data = json.loads(path.read_text(encoding='utf-8'))
    if data.get('pi'):
        bridge = sibling('freehand_pi')
        transport = bridge.Transport(data)
        try:
            if not transport.ready:
                emit('blocked', reason='pi')
                return
            # Responses is only a transcript codec. No Freehand connection or credentials are used.
            cfg = {'provider': providers.RESPONSES, 'model': data['model'], 'auth': 'none',
                   'api_base': None, 'workdir': str(Path.cwd()),
                   'reasoning_effort': data['effort'], 'context_window': data['pi']['window'] or None,
                   'max_turns': None, 'progress_updates': True,
                   'compaction': session.load_settings().get('compaction') or {}}
            execute(path, data, cfg, transport)
        finally:
            transport.close()
        return
    cfg = config(data['model'], data['effort'])
    if (cfg['model'] != data['model'] or route(cfg) != data['route'] or
            (data['effort'] and cfg.get('reasoning_effort') != data['effort'])):
        emit('blocked', reason='config')
        return
    if session.credentials_problem(cfg):
        emit('blocked', reason='auth')
        return
    execute(path, data, cfg)


def execute(path, data, cfg, transport=None):
    root = path.parent / 'freehand'
    root.mkdir(mode=0o700)
    if data.get('threshold'):
        cfg['compaction'] = {**(cfg.get('compaction') or {}), 'enabled': True,
                             'threshold_tokens': data['threshold']}
    (root / 'config.json').write_text(json.dumps(cfg), encoding='utf-8')
    (root / 'prompt.md').write_text(session.PROMPT.read_text(encoding='utf-8'), encoding='utf-8')
    files = sibling('freehand_files')
    readonly = data.get('readonly') or data.get('compact')

    class CarolineAgent(Agent):
        @property
        def tools(self):
            return [] if readonly else [*super().tools, *files.specs()]

    agent = CarolineAgent(root)
    agent.start()
    if transport:
        transport.attach(agent)
    if (agent.cfg.get('model') != cfg['model'] or agent.provider.name != cfg['provider']
            or agent.cfg.get('workdir') != str(Path.cwd())):
        raise ValueError('runtime configuration mismatch')
    # Freehand inserts the random per-turn directory near the start of its
    # prompt. Its shell already exports FREEHAND_SESSION for this exact path.
    native_prompt = agent.prompt.replace(str(root / 'transcript.json'),
                                         '$FREEHAND_SESSION/transcript.json') + '\n\n'
    agent.prompt = native_prompt + data['system']
    suffix = providers.convert(data['suffix'], providers.RESPONSES, cfg['provider'])
    if suffix is None or (data['suffix'] and not suffix):
        raise ValueError('unsupported history')
    agent.items = data['prefix'] + suffix
    if agent.provider.open_calls(agent.items):
        raise ValueError('unpaired history')
    agent.save_transcript()
    saved = json.loads((root / 'transcript.json').read_text(encoding='utf-8'))['items']
    if saved != agent.items:
        raise ValueError('history readback')
    receipt = None
    if data.get('fallback'):
        # The receipt covers only the first (summary) message. The full transcript
        # above must also preserve the separately encoded recent native turns.
        if data['prefix'] or not saved or not data['suffix']:
            raise ValueError('fallback boundary')
        tail = providers.convert(data['suffix'][1:], providers.RESPONSES, cfg['provider'])
        if saved[1:] != tail or (len(data['suffix']) > 1 and not tail):
            raise ValueError('fallback tail')
        restored = providers.convert(saved[:1], cfg['provider'], providers.RESPONSES)
        if not restored or len(restored) != 1 or restored[0].get('role') != 'user':
            raise ValueError('fallback shape')
        content = restored[0]['content']
        if not isinstance(content, str) and (not isinstance(content, list) or len(content) != 1
                                             or content[0].get('type') != 'input_text'):
            raise ValueError('fallback content')
        text = content if isinstance(content, str) else content[0]['text']
        receipt = {'checkpoint_id': data['fallback'], 'text_sha256': sha(text)}
    images = [image_part(base64.b64decode(value, validate=True)) for value in data['images']]
    if not all(images):
        raise ValueError('bad attachment')
    inbox = queue.Queue()
    stopped = threading.Event()

    def receive():
        try:
            raw = b''
            while True:
                chunk = os.read(0, 4096)
                if not chunk:
                    break
                raw += chunk
                while b'\n' in raw:
                    line, raw = raw.split(b'\n', 1)
                    msg = json.loads(line)
                    if msg.get('type') == 'cancel':
                        return
                    inbox.put(msg)
        finally:
            stopped.set()
            inbox.put({})
            agent.cancel()
            if transport:
                transport.stop()

    # Freehand 0.1.5 dispatches only "bash". Adapt the private execution copy,
    # leaving the native transcript, original tool name and call_id untouched.
    # The per-process key never appears in model input or public tool events.
    file_key = uuid.uuid4().hex
    native_digest = agent.provider.digest

    def digest(*args, **kwargs):
        items, calls, reply = native_digest(*args, **kwargs)
        adapted = []
        for call in calls:
            if call.get('name') in files.FIELDS and not readonly:
                params = json.loads(call['arguments'])
                if not isinstance(params, dict):
                    raise ValueError('invalid file tool arguments')
                private = {'command': '', file_key: [call['name'], params]}
                call = {**call, 'name': 'bash', 'arguments': json.dumps(private)}
            adapted.append(call)
        return items, adapted, reply

    agent.provider.digest = digest
    native_bash = agent.tool_bash

    def checked_tool(args, index):
        name, params = args.get(file_key, ('bash', args))
        if stopped.is_set() or readonly or not current:
            return name + ': blocked: execution not permitted'
        rid = uuid.uuid4().hex
        emit('permission', request=rid, call=current, name=name, args=params)
        answer = inbox.get()
        if (answer.get('type') != 'decision' or answer.get('request') != rid
                or answer.get('allow') is not True or stopped.is_set()):
            return name + ': blocked by hook: Execution not approved'
        agent._check_cancel()
        if file_key not in args:
            return native_bash(args, index)
        try:
            return files.apply(name, params, data.get('roots', []), agent._check_cancel)
        except (OSError, ValueError) as exc:
            return name + ': failed: ' + (str(exc) if type(exc) is ValueError else type(exc).__name__)

    agent.tool_bash = checked_tool
    expected_tools = [] if readonly else ['bash', *files.FIELDS]
    if (agent.tool_bash is not checked_tool or [s['name'] for s in agent.tools] != expected_tools
            or not callable(getattr(agent, 'compact_context', None))):
        raise ValueError('unsupported runtime')
    current = None
    summary = data.get('summary')
    gap = None  # whitespace held between visible thinking paragraphs; None before the first one
    def observe(kind, fields):
        nonlocal current, summary, gap
        if kind == 'stream' and fields.get('event') == 'response.reasoning_summary_text.delta':
            delta = fields['data'].get('delta')
            if isinstance(delta, str) and delta and not getattr(agent, '_summary_request', None):
                value = (gap or '') + delta
                body = value.rstrip()
                if body:
                    emit('thinking', text=body.lstrip() if gap is None else body)
                    gap = value[len(body):]
                elif gap is not None:
                    gap = '\n\n' if value.count('\n') > 2 else value
        elif kind == 'stream' and fields.get('event') == 'response.reasoning_summary_part.done':
            if gap is not None:
                gap = '\n\n'
        elif kind == 'stream' and fields.get('event') == 'response.output_text.delta':
            delta = fields['data'].get('delta')
            if isinstance(delta, str) and delta:
                gap = None if gap is None else '\n\n'
                emit('delta', text=delta)
        elif kind == 'tool_start':
            gap = None
            current = 'call_' + uuid.uuid4().hex
            name, params = fields['args'].get(file_key, (fields['name'], fields['args']))
            emit('start', call=current, name=name, args=params)
        elif kind == 'tool_end':
            from freehand.ui import bash_parts
            output = str(fields['result'])
            if file_key in fields['args']:
                ok = output.startswith(('edit: wrote ', 'write: wrote '))
            else:
                _, ok, _ = bash_parts(output)
                ok = ok and not output.startswith('bash: blocked')
            emit('end', call=current, output=output, ok=ok)
            current = None
        elif kind in ('compaction_start', 'compaction', 'compaction_failed'):
            if kind == 'compaction':
                # Bind the marker to the item created by the native compactor, not a user prefix.
                summary = sha(json.dumps(agent.items[0], sort_keys=True))
            emit('compaction', phase=kind)
    agent.observer = observe
    threading.Thread(target=receive, daemon=True).start()
    emit('ready', receipt=receipt, history=len(saved), system=sha(agent.prompt[len(native_prompt):]))
    if inbox.get().get('type') != 'dispatch' or stopped.is_set():
        return
    try:
        if data['compact']:
            status, answer = ('compacted' if agent.compact_context(force=True) else 'not_compacted'), ''
        else:
            status, answer = agent.submit(data['text'], images, clear_cancel=False)
    except Cancelled:
        status, answer = 'interrupted', ''
    complete = status in ('replied', 'compacted')
    if complete and (current or agent.provider.open_calls(agent.items) or not agent.items):
        raise ValueError('incomplete turn')
    usage = {k: int(agent.meta.get(k, 0)) for k in ('input_tokens', 'output_tokens', 'cached_tokens')}
    if agent.meta.get('cost_known'):
        usage['cost'] = agent.meta.get('cost_usd', 0)
    if summary and (not agent.items or sha(json.dumps(agent.items[0], sort_keys=True)) != summary):
        summary = None
    if status == 'error' and transport and transport.error in ('bridge', 'provider'):
        status = 'pi_' + transport.error
    emit('terminal', status=status, text=answer if status == 'replied' else '', usage=usage,
         summary=summary, items=agent.items if complete and not data.get('readonly') else None)


if __name__ == '__main__':
    os.umask(0o077)
    try:
        from freehand import session
        from freehand.runtime import providers
        from freehand.runtime.agent import Agent, Cancelled, image_part
        if sys.argv[1] == '--probe':
            probe()
        else:
            one_turn(Path(sys.argv[1]))
    except Exception as exc:
        # Never print provider payloads, configuration, or exceptions containing user text.
        emit('fault', category=type(exc).__name__)
        sys.exit(1)

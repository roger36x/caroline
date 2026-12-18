"""Freehand native snapshots stay private. Only reviewed events cross bindings."""
import json
from .codex_codec import encode_round as responses_round
from .store import SourceVerificationError

CODEC_VERSION = 'freehand-python-v1'
TOOLS = ('bash', 'edit', 'write')


def encode_round(row, *, model_image_limit=False):
    # Freehand converts Responses to the selected provider. Do not feed other
    # engines' private reasoning, injected metadata or executable custom tools.
    if isinstance(row.get('public'), list):
        row = {**row, 'public': [item for item in row['public']
                               if not isinstance(item, dict) or item.get('type') != 'reasoning']}
    items = responses_round(row, model_image_limit=model_image_limit)
    for item in items:
        item.pop('id', None)
        item.pop('internal_chat_message_metadata_passthrough', None)
        item.pop('phase', None)
        if item['type'] == 'custom_tool_call':
            item.update(type='function_call', arguments=json.dumps({'input': item.pop('input')}))
        elif item['type'] == 'custom_tool_call_output':
            item['type'] = 'function_call_output'
    return items


def public(entries):
    result, opened, used = [], None, set()
    answered = False
    for item in entries:
        kind, call = item.get('type'), item.get('call')
        if answered:
            raise SourceVerificationError('Freehand entry after final response')
        if (kind == 'start' and not opened and isinstance(call, str) and call and call not in used
                and isinstance(item.get('args'), dict) and item.get('name') in TOOLS):
            used.add(call)
            opened = call
            result.append({'type': 'function_call', 'call_id': call, 'name': item['name'],
                           'arguments': json.dumps(item['args'], ensure_ascii=False, separators=(',', ':'))})
        elif kind == 'end' and opened and call == opened and isinstance(item.get('output'), str):
            opened = None
            result.append({'type': 'function_call_output', 'call_id': call, 'output': item['output']})
        elif kind == 'answer' and not opened and isinstance(item.get('text'), str) and item['text'].strip():
            answered = True
            result.append({'type': 'message', 'role': 'assistant',
                           'content': [{'type': 'output_text', 'text': item['text']}]})
        else:
            raise SourceVerificationError('Freehand invalid native event or tool pair')
    return result

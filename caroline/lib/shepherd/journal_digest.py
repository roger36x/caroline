"""Recorded outcomes of rounds that a bounded fallback context cannot carry.

The journal already holds one-line, model-written conclusions that cite their
round. Reading it is local: no model call, and nothing is written.

When: only while a bounded fallback context is being built, and only for
rounds that are not loaded as whole turns. Ordinary turns, exact history and
derived recap or peer views never receive journal entries.
How many: a fixed entry ceiling and a share of the fallback text budget;
standing outcomes are kept before routine ones, newest first. An ask that a
later round answered on the same topic stays, marked, and gives way first.
"""
import json
import re

from .history_safety import redact_history_text

MAX_ENTRIES = 120
# The journal often restates one outcome in neighbouring rounds.
MAX_PER_TOPIC_KIND = 2
# Share of the fallback budget that entries may take; the rest stays with excerpts.
BUDGET_SHARE = 3
MIN_TOKENS = 200
ENTRY_CHARS = 400
# Decisions and blockers describe standing state; asks and findings explain it;
# completed, sent and received work is the first to give way.
_TIERS = (('决定', '受阻'), ('提出', '发现'), ('完成', '发出', '收到'))
# A topic is coarser than one matter, so a later outcome marks an earlier ask
# instead of removing it: the ask may still be open.
_ASKS = ('提出',)
_ANSWERS = ('完成', '决定')
_REF = re.compile(r'^([A-Za-z0-9_\-]+)#(\d+)$')
_HEADER = ('Journal entries recorded after earlier rounds that are not loaded below '
           '(one line per outcome: #round, kind, topic, text). They are notes, not the '
           'original record: retrieve the cited round before relying on a detail. '
           '"[later: #round kind]" marks an ask that a later round on the same topic '
           'may have settled; check that round before treating the ask as open.')


def fork_origin(state):
    """(source conversation, last inherited round) of a forked conversation."""
    for event in (state or {}).get('audit_events') or ():
        if isinstance(event, dict) and event.get('kind') == 'conversation_forked':
            source, through = event.get('source_conversation_id'), event.get('through_seq')
            if isinstance(source, str) and source and type(through) is int and through > 0:
                return source, through
    return None


def token_budget(history_budget):
    share = int(history_budget or 0) // BUDGET_SHARE
    return share if share >= MIN_TOKENS else 0


def tokens(text):
    """Same measure as the fallback encoder: serialized UTF-8 bytes, three per token."""
    return (len(json.dumps(text, ensure_ascii=False).encode('utf-8')) + 2) // 3 if text else 0


def _candidates(rows, conversation_id, through_seq, origin):
    """Live entries for rounds 1..through_seq, in recorded order."""
    limits = {conversation_id: through_seq}
    if origin and origin[0] != conversation_id:
        # Inherited rounds keep their sequence numbers; their entries were
        # recorded under the source conversation.
        limits[origin[0]] = min(origin[1], through_seq)
    replaced, fixes, found = set(), {}, []
    for row in rows:
        if not isinstance(row, dict):
            continue
        if row.get('type') == 'fix':
            if row.get('target') and row.get('text'):
                fixes[row['target']] = str(row['text'])
            continue
        if row.get('type') != 'entry':
            continue
        if row.get('replaces'):
            replaced.add(row['replaces'])
        match = _REF.match(str(row.get('ref') or ''))
        if not match or match.group(1) not in limits:
            continue
        seq = int(match.group(2))
        if seq < 1 or seq > limits[match.group(1)]:
            continue
        # A child's first entries can sit on its last inherited round; the
        # source keeps authority over rounds both conversations recorded.
        if origin and match.group(1) == conversation_id and seq < origin[1]:
            continue
        found.append((seq, len(found), row))
    live = []
    for seq, order, row in found:
        if row.get('excluded') is True or row.get('id') in replaced:
            continue
        text = ' '.join(str(row.get('text') or '').split())
        if not text or not row.get('kind'):
            continue
        fix = fixes.get(row.get('id'))
        if fix:
            text += ' [corrected: ' + ' '.join(fix.split()) + ']'
        topic = ' '.join(str(row.get('topic') or '').split())
        live.append((seq, order, str(row['kind']), text, topic))
    answers = {}
    for seq, _, kind, _, topic in live:
        if topic and kind in _ANSWERS:
            answers.setdefault(topic, []).append((seq, kind))
    out = []
    for seq, order, kind, text, topic in live:
        line = redact_history_text(f'#{seq} {kind}' + (f' [{topic}]' if topic else '') + ' ' + text,
                                   ENTRY_CHARS)
        # Only a later round answers an ask; the same round usually records both.
        later = min((item for item in answers.get(topic, ()) if item[0] > seq), default=None) \
            if kind in _ASKS else None
        if later:
            line += f' [later: #{later[0]} {later[1]}]'
        out.append((seq, order, kind, line, topic, later is not None))
    return out


def select(rows, conversation_id, through_seq, budget_tokens, *, origin=None):
    """Return (section text, entry count); ('', 0) when nothing applies."""
    budget = int(budget_tokens or 0) - tokens(_HEADER)
    if through_seq < 1 or int(budget_tokens or 0) < MIN_TOKENS:
        return '', 0
    candidates = _candidates(rows, conversation_id, through_seq, origin)
    chosen, used, per_topic = [], 0, {}
    ranked = {kind: index for index, kinds in enumerate(_TIERS) for kind in kinds}
    # Unknown kinds and answered asks rank last instead of disappearing.
    def tier(item):
        return len(_TIERS) if item[5] else ranked.get(item[2], len(_TIERS))
    for item in sorted(candidates, key=lambda x: (tier(x), -x[0], -x[1])):
        if len(chosen) >= MAX_ENTRIES:
            break
        group = (item[4], item[2])
        if item[4] and per_topic.get(group, 0) >= MAX_PER_TOPIC_KIND:
            continue
        cost = tokens(item[3]) + 1
        if used + cost > budget:
            continue
        chosen.append(item)
        used += cost
        per_topic[group] = per_topic.get(group, 0) + 1
    if not chosen:
        return '', 0
    chosen.sort(key=lambda x: (x[0], x[1]))
    return _HEADER + '\n' + '\n'.join(item[3] for item in chosen), len(chosen)


def digest(data_home, conversation_id, through_seq, budget_tokens, *, origin=None):
    """Read the journal under data_home. Any failure yields no section."""
    if not data_home or not budget_tokens:
        return '', 0
    try:
        import event_store
        return select(event_store.scan(data_home), conversation_id, through_seq,
                      budget_tokens, origin=origin)
    except Exception:
        try:
            import deskcfg
            deskcfg.log('shepherd', f'{str(conversation_id)[:16]} 流水读取失败，本次未带入')
        except Exception:
            pass
        return '', 0

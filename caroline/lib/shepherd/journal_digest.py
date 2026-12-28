"""Recorded outcomes of rounds that a bounded fallback context cannot carry.

The journal already holds one-line, model-written conclusions that cite their
round. Reading it is local: no model call, and nothing is written.

When: only while a bounded fallback context is being built, and only for
rounds that are not loaded as whole turns. Ordinary turns, exact history and
derived recap or peer views never receive journal entries.
How many: a fixed entry ceiling and a share of the fallback text budget;
standing outcomes are kept before routine ones, newest first. An entry that a
later record settled stays, marked, and gives way first; so does an ask that a
later round answered on the same topic. Whether an entry is settled is looked
up by its id (a record that points at it, or the project-memory items it
supports), never guessed from wording.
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
_TIERS = (('决定', '受阻'), ('提出', '发现'))
# Entries the project memory already absorbed rank after open ones: the memory
# travels in the same context. Settled and routine entries rank last.
_ADOPTED_TIER, _LAST_TIER = 2, 3
# Kinds of record that can settle another entry.
_CLOSERS = ('完成', '决定', '收到', '发现')
# A topic is coarser than one matter, so a later outcome marks an earlier ask
# instead of removing it: the ask may still be open.
_ASKS = ('提出',)
_ANSWERS = ('完成', '决定')
_REF = re.compile(r'^([A-Za-z0-9_\-]+)#(\d+)$')
_HEADER = ('Journal entries recorded after earlier rounds that are not loaded below '
           '(one line per outcome: #round, kind, topic, text). They are notes, not the '
           'original record: retrieve the cited round before relying on a detail. '
           '"[later: #round kind]" marks an ask that a later round on the same topic '
           'may have settled; check that round before treating the ask as open. '
           '"[closed: #round]" marks an entry that a later record points at as settled: '
           'it is no longer open or blocking. '
           # These notes travel with sources written at other times, which can disagree.
           'When sources disagree, weigh each by what it knows: the recent verified rounds are '
           'the latest word on what the user decided, the task ledger is the authority on task '
           'state, the project memory outranks these notes, and an earlier checkpoint summary '
           'yields to all of them. None of them is live state.')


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


def _round(row):
    match = _REF.match(str((row or {}).get('ref') or ''))
    return int(match.group(2)) if match else 0


def settled_by_pointer(rows):
    """{entry id: round of the record that points at it as settled}.

    A pointer whose own record was later replaced or corrected does not count.
    """
    void, found = set(), {}
    rows = [row for row in rows if isinstance(row, dict)]
    for row in rows:
        if row.get('type') == 'fix' and row.get('target'):
            void.add(row['target'])
        elif row.get('type') == 'entry' and row.get('replaces'):
            void.add(row['replaces'])
    for row in rows:
        if (row.get('type') == 'entry' and row.get('kind') in _CLOSERS and row.get('id') not in void
                and isinstance(row.get('closes'), list)):
            for target in row['closes']:
                found.setdefault(str(target), _round(row))
    return found


def _candidates(rows, conversation_id, through_seq, origin, settled=None, adopted=(), after_seq=0):
    """Live entries for rounds after_seq+1..through_seq, in recorded order."""
    settled, adopted = settled or {}, set(adopted or ())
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
        if seq <= after_seq or seq > limits[match.group(1)]:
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
        if row.get('id') in settled:
            closer = settled[row['id']]
            text += f' [closed: #{closer}]' if closer else ' [closed]'
        live.append((seq, order, str(row['kind']), text, topic, row.get('id')))
    answers = {}
    for seq, _, kind, _, topic, _ in live:
        if topic and kind in _ANSWERS:
            answers.setdefault(topic, []).append((seq, kind))
    out = []
    for seq, order, kind, text, topic, row_id in live:
        line = redact_history_text(f'#{seq} {kind}' + (f' [{topic}]' if topic else '') + ' ' + text,
                                   ENTRY_CHARS)
        # Only a later round answers an ask; the same round usually records both.
        later = min((item for item in answers.get(topic, ()) if item[0] > seq), default=None) \
            if kind in _ASKS else None
        if later:
            line += f' [later: #{later[0]} {later[1]}]'
        out.append((seq, order, kind, line, topic, later is not None or row_id in settled,
                    row_id in adopted))
    return out


def select(rows, conversation_id, through_seq, budget_tokens, *, origin=None, settled=None, adopted=(),
           after_seq=0):
    """Return (section text, entry count); ('', 0) when nothing applies.

    ``settled`` maps entry ids to the round that settled them; ``adopted`` holds
    the ids the project memory already absorbed. Both are optional knowledge
    from outside the journal rows.
    """
    rows = list(rows)
    settled = {**settled_by_pointer(rows), **(settled or {})}
    budget = int(budget_tokens or 0) - tokens(_HEADER)
    if through_seq < 1 or int(budget_tokens or 0) < MIN_TOKENS:
        return '', 0
    candidates = _candidates(rows, conversation_id, through_seq, origin, settled, adopted, after_seq)
    chosen, used, per_topic = [], 0, {}
    ranked = {kind: index for index, kinds in enumerate(_TIERS) for kind in kinds}
    # Unknown kinds, settled entries and answered asks rank last instead of disappearing.
    def tier(item):
        if item[5]:
            return _LAST_TIER
        open_tier = ranked.get(item[2], _LAST_TIER)
        return _ADOPTED_TIER if item[6] and open_tier < _ADOPTED_TIER else open_tier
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


def _memory_knowledge(rows, conversation_id, origin, memory_root):
    """What the project memory knows about this conversation's entries.

    Returns ({entry id: round that settled it}, ids the memory absorbed). Any
    failure yields empty knowledge: an entry is then shown as open, never as
    settled.
    """
    sources = {conversation_id} | ({origin[0]} if origin else set())
    workflows = {row.get('workflow') for row in rows if isinstance(row, dict) and row.get('workflow')
                 and str(row.get('ref') or '').split('#', 1)[0] in sources}
    settled, adopted = {}, set()
    for workflow in workflows:
        try:
            from memory_engine import project_memory
            try:
                import memory_host
                tasks = memory_host.tasks_of(workflow)
            except Exception:
                tasks = None
            own = [row for row in rows if isinstance(row, dict) and row.get('workflow') == workflow]
            found, absorbed = project_memory.entry_knowledge(memory_root, workflow, own, tasks)
            settled.update(found)
            adopted.update(absorbed)
        except Exception:
            continue
    return settled, adopted


def digest(data_home, conversation_id, through_seq, budget_tokens, *, origin=None, memory_root=None,
           after_seq=0):
    """Read the journal under data_home. Any failure yields no section.

    ``memory_root`` lets entries be marked from the project-memory item states;
    when omitted it is resolved for the running backend's own data home only.
    """
    if not data_home or not budget_tokens:
        return '', 0
    try:
        import event_store
        rows = list(event_store.scan(data_home))
        settled, adopted = {}, set()
        try:
            if memory_root is None:
                import os
                import deskcfg
                if os.path.realpath(str(data_home)) == os.path.realpath(str(deskcfg.DATA_HOME)):
                    memory_root = os.path.join(deskcfg.REPO_ROOT, '.memory')
            if memory_root:
                settled, adopted = _memory_knowledge(rows, conversation_id, origin, memory_root)
        except Exception:
            settled, adopted = {}, set()
        return select(rows, conversation_id, through_seq, budget_tokens, origin=origin,
                      settled=settled, adopted=adopted, after_seq=after_seq)
    except Exception:
        try:
            import deskcfg
            deskcfg.log('shepherd', f'{str(conversation_id)[:16]} 流水读取失败，本次未带入')
        except Exception:
            pass
        return '', 0

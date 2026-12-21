"""Exercise user-initiated recovery separately from blind transport replay."""
from unittest.mock import patch

import pytest

from shepherd.context_admission import native_compaction_target, rejection_budget
from shepherd.pi_compaction import pi_compaction_frame
from shepherd.context_budget import estimate_context_tokens
from shepherd.harness import ExecutionHarness
from shepherd.projector import ReadProjector
from shepherd.service import Service
from shepherd.source_resolver import SourceResolver
from shepherd.store import Conflict
from test_shepherd_bounded_admission import append_history
from test_shepherd_context_admission import setup, RejectingRunner, run
from test_shepherd_unified_storage import ENGINES, JournalRunner

pytestmark = pytest.mark.usefixtures('skip_disk_sync')


def test_automatic_targets_do_not_override_manual_or_unsupported_routes():
    for engine in ('pi', 'claude', 'codex'):
        assert native_compaction_target(engine, 0, '') == 0
        assert native_compaction_target(engine, 64000, '') == 0
        assert native_compaction_target(engine, 1000000, '400000') == 0
    assert native_compaction_target('claude', 200000, '') == 150000
    assert native_compaction_target('codex', 272000, '') == 200000
    assert native_compaction_target('codex', 1000000, '') == 600000
    assert native_compaction_target('freehand', 1000000, '') == 0
    assert native_compaction_target('antigravity', 1000000, '') == 0
    target = native_compaction_target('pi', 443000, '')
    opts = {'_auto_compact_target':target, '_context_window':443000}
    assert pi_compaction_frame(opts)['threshold'] == 332250
    assert pi_compaction_frame({**opts, 'autocompact':'200000'})['threshold'] == 200000
    assert pi_compaction_frame({**opts, '_context_window':64000})['threshold'] == 0


def test_cooldown_is_not_a_permanent_route_limit():
    receipt = {'history_tokens': 4096}
    boundary = {'committed_at': 100}
    def limit(at, retry=False, recovered=False):
        return rejection_budget(receipt, boundary, retry=retry, recovered=recovered, now=at)
    assert limit(101) == 4096
    assert limit(101, recovered=True) is None
    assert limit(1900) is None
    assert limit(1900, retry=True) == 4096
    receipt['history_tokens'] = 0
    assert limit(101) is None and limit(101, retry=True) == 0


@pytest.mark.parametrize('engine', ENGINES)
@pytest.mark.parametrize('action', ['reopen', 'return', 'compact'])
def test_small_rejection_does_not_disable_later_user_requests(tmp_path, engine, action):
    s = Service(tmp_path, storage='unified')
    s.create('admit', engine, tmp_path)
    active = s.active('admit')
    c, lease = s.connector(active['binding']), active['lease']
    public = [{'type':'message','role':'assistant','content':[{'type':'output_text','text':'ok'}]}]
    ExecutionHarness(s.coordinator, c, JournalRunner(c, public)).run('admit',
        lease_id=lease['lease_id'], generation=lease['generation'], prompt='prior')
    failed = RejectingRunner(c)
    assert run(s, c, lease, failed)['terminal_state'] == 'failed_recoverable'
    assert failed.calls == 1
    key = c.admission['context_key']
    evidence = c.archive.context_limit(key)
    assert evidence['history_tokens'] < 2048
    s = Service(tmp_path, storage='unified')
    if action == 'return':
        s.switch('admit', 'pi' if engine != 'pi' else 'claude', tmp_path)
        s.switch('admit', engine, tmp_path)
    active = s.active('admit')
    c, lease = s.connector(active['binding']), active['lease']
    fresh = RejectingRunner(c, failures=0)
    fresh.options['_context_window'] = 1000000
    result = ExecutionHarness(s.coordinator, c, fresh).run('admit',
        lease_id=lease['lease_id'], generation=lease['generation'], attempt_id='new-request',
        prompt='/compact' if action == 'compact' else 'ok')
    assert result['terminal_state'] == 'completed' and fresh.calls == 1
    assert c.archive.context_limit(key) == evidence


@pytest.mark.parametrize('engine', ENGINES)
def test_tail_scales_with_window_without_replaying_summary(tmp_path, engine):
    s, c, lease = setup(tmp_path, engine)
    append_history(s, c, lease)
    lengths = []
    for window in (64000, 272000, 1000000):
        opts = {'model':'fixture', '_context_window':window, '_current_tokens':2000,
                '_context_admission':True}
        _, cp, rows = c.context(opts, read_only=True)
        lengths.append(len(rows))
        if window == 1000000:
            assert cp is None and len(rows) == 31
            continue
        native = cp['payload']['native']
        marker = native['degraded_context']
        assert marker['total_rounds'] == 31
        assert marker['loaded_rounds'] == marker['full_tail'] == len(rows)
        assert cp['through_seq'] == marker['omitted_rounds'] == rows[0]['seq'] - 1
        assert [row['seq'] for row in rows] == list(range(32-len(rows), 32))
        assert 'prior decision' in str(native['items'])
        assert 'Round 31 (' not in str(native['items'])
        combined = native['items'] + [item for row in rows for item in c.encode(row)]
        assert estimate_context_tokens(combined) <= c.admission['history_tokens']
        assert c.admission['history_tokens'] <= window - max(window//10, 8192) - 2000
    assert 0 < lengths[0] < 12 < lengths[1] < lengths[2]


@pytest.mark.parametrize('engine', ENGINES)
def test_prefix_reserve_does_not_evict_a_whole_turn_that_fits(tmp_path, engine):
    """Two tool-heavy turns nearly fill the window; the prefix needs little."""
    from shepherd import context_fallback as fallback
    s, c, lease = setup(tmp_path, engine)
    for index in range(4):
        public = [{'type':'message', 'role':'assistant', 'content':[
            {'type':'output_text', 'text':f'reply {index} ' + 'x' * 200000}]}]
        ExecutionHarness(s.coordinator, c, JournalRunner(c, public)).run('admit',
            lease_id=lease['lease_id'], generation=lease['generation'], prompt=f'large {index}')
    total = len(s.coordinator.state('admit')['rounds'])
    projector = ReadProjector(s.store, SourceResolver([c]))
    sizes = [estimate_context_tokens(c.encode(row)) for row in projector.project('admit', total - 1)]
    # Capacity leaves 6,000 tokens beyond the two newest turns: less than the
    # customary 16,384 reserve, more than the excerpted prefix needs.
    window = (sum(sizes) + 6000 + 2000) * 10 // 9 + 1
    opts = {'model':'fixture', '_context_window':window, '_current_tokens':2000,
            '_context_admission':True}
    capacity = window - 2000 - max(8192, window // 10)
    assert sum(sizes) + fallback.prefix_reserves(capacity)[0] <= capacity < sum(sizes) + fallback.prefix_reserves(capacity)[1]
    _, cp, rows = c.context(opts, read_only=True)
    info = cp['payload']['native']['degraded_context']
    assert [row['seq'] for row in rows] == [total - 1, total] and info['full_tail'] == 2
    assert 'mixed_history_over_budget' not in c.admission
    combined = cp['payload']['native']['items'] + [item for row in rows for item in c.encode(row)]
    assert estimate_context_tokens(combined) <= c.admission['history_tokens'] <= capacity


def test_clip_tool_outputs_keeps_pairs_images_and_the_source_row():
    from shepherd import context_fallback as fallback
    long = 'head ' + 'x' * 9000 + ' end'
    image = {'type':'input_image', 'image_url':'data:image/png;base64,' + 'A' * 9000}
    public = [{'type':'message', 'role':'assistant', 'content':[{'type':'output_text', 'text':long}]},
              {'type':'function_call', 'call_id':'a', 'name':'read', 'arguments':long},
              {'type':'function_call_output', 'call_id':'a', 'output':long},
              {'type':'custom_tool_call', 'call_id':'b', 'name':'patch', 'input':'{}'},
              {'type':'custom_tool_call_output', 'call_id':'b',
               'output':[{'type':'input_text', 'text':long}, image]},
              {'type':'function_call', 'call_id':'c', 'name':'read', 'arguments':'{}'},
              {'type':'function_call_output', 'call_id':'c', 'output':'short'}]
    row = {'seq':3, 'public':public}
    before = repr(row)
    short, clipped = fallback.clip_tool_outputs(row)
    assert clipped == 2 and repr(row) == before and short is not row
    out = short['public']
    assert [(i['type'], i.get('call_id')) for i in out] == [(i['type'], i.get('call_id')) for i in public]
    assert out[0] is public[0] and out[1] is public[1] and out[6] is public[6]
    text = out[2]['output']
    assert len(text) == 2000 and text.startswith('head ') and text.endswith(' end')
    assert f'{len(long) - 2000} characters of this historical tool output omitted' in text
    assert out[4]['output'][1] is image and len(out[4]['output'][0]['text']) == 2000
    assert fallback.clip_tool_outputs(short) == (short, 0)


def test_turn_with_many_tool_outputs_is_bounded_as_a_whole():
    from shepherd import context_fallback as fallback
    def turn(count, size):
        public = []
        for index in range(count):
            public += [{'type':'function_call', 'call_id':f'c{index}', 'name':'read', 'arguments':'{}'},
                       {'type':'function_call_output', 'call_id':f'c{index}',
                        'output':f'begin {index} ' + 'x' * size + f' finish {index}'}]
        return {'seq':5, 'public':public}
    def texts(row):
        return [item['output'] for item in row['public'] if item['type'] == 'function_call_output']
    # 60 outputs of about 1,500 characters: each is under the per-output limit, the turn is not.
    row = turn(60, 1480)
    short, clipped = fallback.clip_tool_outputs(row)
    assert clipped == 60 and len(short['public']) == len(row['public'])
    assert sum(map(len, texts(short))) <= fallback.HISTORY_TURN_TOOL_OUTPUT_CHARS
    assert len({len(text) for text in texts(short)}) == 1
    for index, text in enumerate(texts(short)):
        assert text.startswith(f'begin {index} ') and text.endswith(f' finish {index}')
    assert fallback.clip_tool_outputs(short) == (short, 0)
    # Short outputs keep their text while long ones in the same turn give way.
    mixed = turn(30, 1480)
    mixed['public'][1] = {**mixed['public'][1], 'output':'tiny'}
    assert texts(fallback.clip_tool_outputs(mixed)[0])[0] == 'tiny'
    # The floor wins over the turn budget; every pair is still present and legible.
    many = turn(400, 1480)
    floored, clipped = fallback.clip_tool_outputs(many)
    assert clipped == 400 and len(floored['public']) == 800
    assert {len(text) for text in texts(floored)} == {fallback.HISTORY_TOOL_OUTPUT_FLOOR_CHARS}
    assert fallback.clip_tool_outputs(floored) == (floored, 0)
    # A turn under both limits is returned as the same object.
    small = turn(10, 1480)
    assert fallback.clip_tool_outputs(small) == (small, 0) and fallback.clip_tool_outputs(small)[0] is small


@pytest.mark.parametrize('engine', ENGINES)
def test_older_tail_turns_carry_clipped_tool_outputs_and_newest_stays_exact(tmp_path, engine):
    s, c, lease = setup(tmp_path, engine)
    for index in range(8):
        public = [{'type':'function_call', 'call_id':f'c{index}', 'name':'read', 'arguments':'{}'},
                  {'type':'function_call_output', 'call_id':f'c{index}',
                   'output':f'begin {index} ' + 'x' * 60000 + f' finish {index}'},
                  {'type':'message', 'role':'assistant', 'content':[
                      {'type':'output_text', 'text':f'reply {index}'}]}]
        ExecutionHarness(s.coordinator, c, JournalRunner(c, public)).run('admit',
            lease_id=lease['lease_id'], generation=lease['generation'], prompt=f'tool {index}')
    total = len(s.coordinator.state('admit')['rounds'])
    exact = ReadProjector(s.store, SourceResolver([c])).project('admit', total - 7)
    one = estimate_context_tokens(c.encode(exact[-1]))
    # Room for two exact tool-heavy turns at most; all eight must be loaded.
    window = (one * 2 + 30000) * 10 // 9
    opts = {'model':'fixture', '_context_window':window, '_current_tokens':2000,
            '_context_admission':True}
    for read_only in (True, False):
        _, cp, rows = c.context(opts, read_only=read_only)
        assert [row['seq'] for row in rows] == list(range(total - 7, total + 1))
        assert rows[-1] == exact[-1]
        for row, source in zip(rows[:-1], exact[:-1]):
            assert row['entry_hash'] == source['entry_hash'] and row['round_id'] == source['round_id']
            assert len(c.encode(row)) == len(c.encode(source))
            text = str(c.encode(row))
            index = row['seq'] - (total - 7)
            assert f'begin {index} ' in text and f' finish {index}' in text
            assert 'characters of this historical tool output omitted' in text
            assert estimate_context_tokens(c.encode(row)) < 2000
        combined = cp['payload']['native']['items'] + [item for row in rows for item in c.encode(row)]
        assert estimate_context_tokens(combined) <= c.admission['history_tokens']
    # A window that holds everything still receives exact history.
    _, cp, rows = c.context({**opts, '_context_window':2000000}, read_only=True)
    assert cp is None and rows[-8:] == exact


def _entry(seq, kind, text, *, conv='admit', topic='', **extra):
    return {'type':'entry', 'id':extra.pop('id', f'ev_{conv}_{seq}_{kind}_{len(text)}'), 'kind':kind,
            'topic':topic, 'text':text, 'ref':f'{conv}#{seq}', **extra}


def test_journal_selection_is_bounded_by_count_budget_and_round():
    from shepherd import journal_digest as journal
    rows = [_entry(1, '完成', 'first done'), _entry(2, '决定', 'use plan A', topic='plan', id='ev_old'),
            _entry(3, '决定', 'use plan B', topic='plan', replaces='ev_old'),
            _entry(4, '发现', 'leaked token=abcdef123456 here', topic='audit'),
            _entry(5, '完成', 'withdrawn', excluded=True),
            _entry(6, '受阻', 'waiting for access', id='ev_fixed'),
            {'type':'fix', 'target':'ev_fixed', 'text':'access granted on round 7'},
            {'type':'task', 'task_id':'t1', 'intent':'complete'},
            _entry(9, '决定', 'belongs to a loaded round'),
            _entry(2, '决定', 'another conversation', conv='other'),
            {'type':'entry', 'kind':'决定', 'text':'no round', 'ref':'admit'}]
    text, count = journal.select(rows, 'admit', 8, 4000)
    lines = text.split('\n')[1:]
    assert count == len(lines) == 4
    # Chronological, cited by round; superseded, withdrawn, foreign and unloaded-round rows are absent.
    assert [line.split(' ')[0] for line in lines] == ['#1', '#3', '#4', '#6']
    assert lines[1] == '#3 决定 [plan] use plan B'
    assert 'abcdef123456' not in text and '[redacted]' in lines[2]
    assert lines[3].endswith('waiting for access [corrected: access granted on round 7]')
    assert 'retrieve the cited round' in text.split('\n')[0]
    # Nothing to say, no budget, or no round to cover: no section at all.
    assert journal.select(rows, 'admit', 0, 4000) == ('', 0)
    assert journal.select(rows, 'admit', 8, journal.MIN_TOKENS - 1) == ('', 0)
    assert journal.select(rows, 'elsewhere', 8, 4000) == ('', 0)
    assert journal.token_budget(599) == 0 and journal.token_budget(6000) == 2000
    # Count ceiling: standing outcomes first, newest first; output stays chronological.
    many = ([_entry(seq, '完成', f'done {seq}') for seq in range(1, 201)]
            + [_entry(seq, '决定', f'decided {seq}') for seq in range(1, 101)])
    text, count = journal.select(many, 'admit', 200, 10 ** 6)
    lines = text.split('\n')[1:]
    assert count == journal.MAX_ENTRIES == 120
    assert sum(' 决定 ' in line for line in lines) == 100
    assert [line for line in lines if ' 完成 ' in line][0] == '#181 完成 done 181'
    assert [int(line[1:].split(' ')[0]) for line in lines] == sorted(int(line[1:].split(' ')[0]) for line in lines)
    # Budget: the same order of preference, never over the token share.
    text, count = journal.select(many, 'admit', 200, 300)
    assert 0 < count < 30 and journal.tokens(text) <= 300
    lines = text.split('\n')[1:]
    decided = [line for line in lines if ' 决定 ' in line]
    # A shorter routine line may fill what the last standing one left over.
    assert len(decided) >= count - 1 and decided[-1] == '#100 决定 decided 100'
    assert decided == [f'#{seq} 决定 decided {seq}' for seq in range(101 - len(decided), 101)]
    # One topic restated round after round keeps only its newest lines.
    echo = [_entry(seq, '决定', f'same decision {seq}', topic='loop') for seq in range(1, 9)]
    assert journal.select(echo, 'admit', 8, 4000)[0].split('\n')[1:] == [
        '#7 决定 [loop] same decision 7', '#8 决定 [loop] same decision 8']


def test_journal_marks_entries_settled_by_id_and_keeps_open_ones_first(monkeypatch):
    from shepherd import journal_digest as journal
    from shepherd import context_fallback
    rows = [_entry(1, '受阻', 'push rejected', id='ev_block'),
            _entry(2, '提出', 'delete the backup branch', id='ev_ask', topic='backup'),
            _entry(3, '决定', 'keep the relay closed', id='ev_keep'),
            _entry(4, '决定', 'ship on monday', id='ev_ship'),
            _entry(5, '发现', 'push went through', id='ev_ok', closes=['ev_block']),
            # A pointer that was itself corrected settles nothing.
            _entry(6, '完成', 'wrong pointer', id='ev_bad', closes=['ev_ship']),
            {'type':'fix', 'target':'ev_bad', 'text':'pointed at the wrong item'}]
    text, count = journal.select(rows, 'admit', 8, 4000, settled={'ev_ask': 7}, adopted={'ev_keep'})
    lines = text.split('\n')[1:]
    assert count == 6
    assert lines[0] == '#1 受阻 push rejected [closed: #5]'
    assert lines[1] == '#2 提出 [backup] delete the backup branch [closed: #7]'
    assert lines[3] == '#4 决定 ship on monday'
    assert '[closed' in text.split('\n')[0]
    # Under pressure: open standing entries, then open findings; absorbed and settled ones give way.
    monkeypatch.setattr(journal, 'MAX_ENTRIES', 2)
    kept = journal.select(rows, 'admit', 8, 4000, settled={'ev_ask': 7}, adopted={'ev_keep'})[0].split('\n')[1:]
    assert kept == ['#4 决定 ship on monday', '#5 发现 push went through']
    monkeypatch.setattr(journal, 'MAX_ENTRIES', 3)
    kept = journal.select(rows, 'admit', 8, 4000, settled={'ev_ask': 7}, adopted={'ev_keep'})[0].split('\n')[1:]
    assert kept[0] == '#3 决定 keep the relay closed'
    # The section says how to weigh the sources that travel with it; the never-clipped
    # prefix stays short so a small budget can still carry a fallback.
    assert 'task ledger is the authority on task state' in text.split('\n')[0]
    assert 'yields to all of them' in text.split('\n')[0]
    assert 'ledger' not in context_fallback._PREFIX


def test_journal_tokens_use_the_fallback_encoder_measure_for_cjk():
    from shepherd import journal_digest as journal
    from shepherd.coordinator import estimate_tokens
    for text in ('plain ascii entry', '底图定为四节，字符上限 6,000。' * 40, 'mixed 混合 "quoted"\nline'):
        assert journal.tokens(text) == estimate_tokens(text)
    assert journal.tokens('') == 0


def test_journal_marks_an_answered_ask_and_lets_it_give_way_first():
    from shepherd import journal_digest as journal
    rows = [_entry(1, '提出', 'sync which branch', topic='sync'),
            _entry(2, '提出', 'install freehand', topic='freehand'),
            _entry(3, '完成', 'synced and restarted', topic='sync'),
            _entry(3, '决定', 'keep the old shell', topic='sync'),
            # Same round, no topic and an earlier answer never settle an ask.
            _entry(4, '提出', 'review the plan', topic='plan'), _entry(4, '决定', 'defer ranking', topic='plan'),
            _entry(5, '提出', 'untitled ask'), _entry(6, '完成', 'untitled work'),
            _entry(7, '完成', 'earlier work', topic='late'), _entry(8, '提出', 'follow up', topic='late')]
    lines = journal.select(rows, 'admit', 8, 4000)[0].split('\n')[1:]
    assert lines[0] == '#1 提出 [sync] sync which branch [later: #3 决定]'
    assert [line for line in lines if '[later:' in line] == lines[:1]
    assert len(lines) == len(rows)
    # The mark survives the per-entry clip.
    long = [_entry(1, '提出', 'x' * 900, topic='sync'), _entry(2, '完成', 'done', topic='sync')]
    assert journal.select(long, 'admit', 2, 4000)[0].split('\n')[1].endswith(' [later: #2 完成]')
    # Under pressure it goes before routine work; an open ask outlasts both.
    pad = ' pad' * 60
    pressed = [_entry(1, '提出', 'answered' + pad, topic='sync'), _entry(2, '完成', 'done' + pad, topic='sync'),
               _entry(3, '提出', 'open' + pad, topic='open')]
    whole = journal.select(pressed, 'admit', 3, 10 ** 6)[0].split('\n')[1:]
    assert [line.split(' ')[0] for line in whole] == ['#1', '#2', '#3'] and whole[0].endswith('[later: #2 完成]')
    cost = [journal.tokens(line) + 1 for line in whole]
    room = journal.tokens(journal._HEADER)
    kept = lambda budget: [line.split(' ')[0] for line in
                           journal.select(pressed, 'admit', 3, budget)[0].split('\n')[1:]]
    assert kept(room + cost[2]) == ['#3']
    assert kept(room + cost[2] + cost[1]) == ['#2', '#3']
    assert kept(room + sum(cost) - 1) == ['#2', '#3'] and kept(room + sum(cost)) == ['#1', '#2', '#3']


def test_fallback_keeps_a_cjk_journal_whole_within_the_budget():
    from shepherd import journal_digest as journal
    from shepherd.context_fallback import degraded_checkpoint
    from shepherd.coordinator import estimate_tokens
    entries = [_entry(seq, '决定', f'第{seq}轮决定：底图保留四节，字符上限调到六千，界面不改。', topic=f't{seq}')
               for seq in range(1, 61)]
    rows = [{'seq':seq, 'outcome':'completed', 'public':[
                {'type':'message', 'role':role, 'content':f'第{seq}轮' + '较长的中文正文。' * 900}
                for role in ('user', 'assistant')]} for seq in range(61, 73)]
    def build(budget, text, count):
        native = degraded_checkpoint(conversation_id='fixture', checkpoint=None, rounds=rows,
            total_rounds=72, through_seq=72, turn_id='last', source_hash='a' * 64,
            history_budget=budget, encode=lambda row: row['public'], target_engine='pi',
            target_model='fixture', journal=text, journal_entries=count)['payload']['native']
        assert native['estimated_tokens'] == estimate_tokens(native['items']) <= budget
        return native['items'][0]['content'][0]['text'], native['degraded_context']
    for budget in (8000, 16000, 32000):
        section, count = journal.select(entries, 'admit', 60, journal.token_budget(budget))
        assert count > 10
        text, info = build(budget, section, count)
        assert section in text and info['journal_entries'] == count
        assert text.index('Journal entries') < text.index('Recent verified rounds')
        # The excerpts were sized in bytes: the newest round is still there.
        assert '第72轮' in text and info['loaded_rounds'] >= 1
    # A section that cannot fit is left out whole, never cut to a fragment.
    section, count = journal.select(entries, 'admit', 60, 10 ** 6)
    text, info = build(1200, section, count)
    assert 'Journal entries' not in text and 'journal_entries' not in info


def test_journal_of_a_forked_conversation_covers_inherited_rounds_from_its_source():
    from shepherd import journal_digest as journal
    state = {'audit_events':[{'kind':'other'}, {'kind':'conversation_forked',
             'source_conversation_id':'parent', 'through_seq':5, 'source_turn_hash':'h'}]}
    origin = journal.fork_origin(state)
    assert origin == ('parent', 5) and journal.fork_origin({}) is None
    assert journal.fork_origin({'audit_events':[{'kind':'conversation_forked',
        'source_conversation_id':'', 'through_seq':5}]}) is None
    rows = [_entry(3, '决定', 'inherited', conv='parent'),
            _entry(6, '决定', 'parent went on alone', conv='parent'),
            _entry(7, '完成', 'child work', conv='child'),
            _entry(9, '完成', 'child later', conv='child')]
    lines = journal.select(rows, 'child', 8, 4000, origin=origin)[0].split('\n')[1:]
    assert lines == ['#3 决定 inherited', '#7 完成 child work']
    # A prefix that ends inside the inherited part never reads past it.
    assert journal.select(rows, 'child', 2, 4000, origin=origin) == ('', 0)
    assert journal.select(rows, 'child', 8, 4000)[0].split('\n')[1:] == ['#7 完成 child work']


@pytest.mark.parametrize('engine', ENGINES)
def test_journal_enters_only_a_bounded_rebuild_and_only_for_unloaded_rounds(tmp_path, engine):
    import event_store
    s, c, lease = setup(tmp_path / 'store', engine)
    append_history(s, c, lease)
    home = tmp_path / 'data'
    for seq, kind, text in ((2, '决定', 'ship the relay on port 8443'), (5, '完成', 'wrote the importer'),
                            (30, '决定', 'recent choice in a loaded round'),
                            (31, '发现', 'latest finding in a loaded round')):
        assert event_store.append(str(home), {'type':'entry', 'workflow':'as-test', 'kind':kind,
            'topic':'relay', 'text':text, 'ref':f'admit#{seq}', 'receipt':f'r-{seq}'}) is not None
    assert event_store.append(str(home), {'type':'entry', 'workflow':'as-test', 'kind':'决定',
        'text':'someone else', 'ref':'other#2', 'receipt':'r-other'}) is not None
    opts = {'model':'fixture', '_context_window':64000, '_current_tokens':2000, '_context_admission':True}
    _, plain, plain_rows = c.context(opts, read_only=True)
    assert 'Journal entries' not in str(plain['payload']['native']['items'])
    assert 'journal_entries' not in plain['payload']['native']['degraded_context']
    for read_only in (True, False):
        _, cp, rows = c.context({**opts, '_journal_home':str(home)}, read_only=read_only)
        native = cp['payload']['native']
        text = str(native['items'])
        assert rows[0]['seq'] > 5 and len(rows) == len(plain_rows)
        assert native['degraded_context']['journal_entries'] == 2
        assert '#2 决定 [relay] ship the relay on port 8443' in text and '#5 完成 [relay] wrote the importer' in text
        assert 'loaded round' not in text and 'someone else' not in text
        assert text.index('Journal entries') < text.index('Verified excerpts of earlier rounds')
        assert 'prior decision' in text
        combined = native['items'] + [item for row in rows for item in c.encode(row)]
        assert estimate_context_tokens(combined) <= c.admission['history_tokens'] <= c.admission['fallback_history_budget']
    # Excerpt-only fallback carries them too; a window that fits everything never does.
    _, cp, rows = c.context({**opts, '_context_window':12000, '_journal_home':str(home)}, read_only=True)
    assert rows == [] and '#2 决定 [relay] ship the relay on port 8443' in str(cp['payload']['native']['items'])
    _, cp, rows = c.context({**opts, '_context_window':2000000, '_journal_home':str(home)}, read_only=True)
    assert cp is None and len(rows) == 31
    # An unreadable journal costs nothing but the section.
    with patch('event_store.scan', side_effect=OSError('disk')):
        _, cp, _ = c.context({**opts, '_journal_home':str(home)}, read_only=True)
    assert cp['payload']['native'] == plain['payload']['native']


@pytest.mark.parametrize('engine', ENGINES)
def test_mixed_prefix_too_small_rebuilds_from_latest_boundary(tmp_path, engine):
    s, c, lease = setup(tmp_path, engine)
    public = [{'type':'message', 'role':'assistant', 'content':[
        {'type':'output_text', 'text':'x' * 38000 + 'latest reply'}]}]
    ExecutionHarness(s.coordinator, c, JournalRunner(c, public)).run('admit',
        lease_id=lease['lease_id'], generation=lease['generation'], prompt='large')
    # 17,500 available. A complete last turn fits, but leaves too little room
    # for the mandatory retrieval instructions. No mocked estimator or failure.
    opts = {'model':'fixture', '_context_window':27692, '_current_tokens':2000,
            '_context_admission':True, '_history_hint':'h' * 12000}
    for read_only in (True, False):
        _, cp, rounds = c.context(opts, read_only=read_only)
        native = cp['payload']['native']
        info = native['degraded_context']
        assert not rounds and 'full_tail' not in info
        assert cp['through_seq'] == 2 and info['loaded_rounds'] == 2
        assert opts['_history_hint'] in str(native['items']) and 'latest reply' in str(native['items'])
        assert c.admission['mixed_history_over_budget'] is True
        assert c.admission['history_tokens'] <= c.admission['fallback_history_budget'] == 16384


def test_switch_and_send_retry_mixed_overflow_as_excerpts_once(tmp_path):
    from shepherd import context_fallback as fallback
    s, c, lease = setup(tmp_path, 'pi')
    append_history(s, c, lease)
    original = fallback.degraded_checkpoint
    attempts = []
    def overflow(**kw):
        attempts.append((kw['full_tail'], kw['through_seq']))
        cp = original(**kw)
        if kw['full_tail']:
            # Simulate a final encoded prefix exceeding the combined budget.
            cp['payload']['native']['items'].append({'text':'x' * 90000})
        return cp
    def preflight(sid, target, cancelled):
        assert s.active(sid)['lease'] == lease
        _, cp, rounds = target.context({'model':'fixture', '_context_window':272000,
            '_current_tokens':2000, '_context_admission':True}, read_only=True, cancelled=cancelled)
        assert not rounds and cp['through_seq'] == 31
        assert cp['payload']['native']['degraded_context']['loaded_rounds'] == 12
    s.context_preflight = preflight
    with patch.object(fallback, 'degraded_checkpoint', overflow):
        active = s.switch('admit', 'claude', tmp_path)
        assert active['binding']['engine'] == 'claude'
        target = s.connector(active['binding'])
        runner = RejectingRunner(target, failures=0)
        runner.options['_context_window'] = 272000
        assert run(s, target, active['lease'], runner)['terminal_state'] == 'completed'
        assert runner.calls == 1 and runner.degraded_context['loaded_rounds'] == 12
        assert runner.degraded_context['omitted_rounds'] == 19
        # Largest tail, customary prefix reserve, then excerpts: three bounded
        # local attempts per preflight and per send, never a loop.
        assert len(attempts) == 6 and attempts[:3] == attempts[3:]
        largest, customary, excerpts = attempts[:3]
        assert largest[0] > customary[0] > 12 and excerpts == (0, 31)
        assert sum(largest) == sum(customary) == 31


def test_mixed_fallback_never_swallows_source_errors_or_loops(tmp_path):
    from shepherd import context_fallback as fallback
    from shepherd.store import SourceVerificationError
    s, c, lease = setup(tmp_path, 'pi')
    append_history(s, c, lease, count=4)
    opts = {'model':'fixture', '_context_window':32000, '_context_admission':True}
    def preflight(sid, target, cancelled):
        target.context(opts, read_only=True, cancelled=cancelled)
    s.context_preflight = preflight
    for error, count in ((SourceVerificationError, 1), (Conflict, 1), (fallback.HistoryBudgetExceeded, None)):
        with patch.object(fallback, 'degraded_checkpoint', side_effect=error('stop')) as build:
            with pytest.raises(error, match='stop'):
                s.switch('admit', 'claude', tmp_path)
            tails = [call.kwargs['full_tail'] for call in build.call_args_list]
            # Budget failures shrink strictly and end with the excerpt plan.
            assert tails[0] > 0 and tails == sorted(set(tails), reverse=True)
            assert len(tails) == count if count else tails[-1] == 0 and len(tails) <= 3
            assert s.active('admit')['lease'] == lease
            assert not s.coordinator.state('admit').get('pending_switch')


def test_selection_preflight_uses_only_own_catalog_and_no_model_call(tmp_path):
    from engine_adapters.bus import EventBus
    from engine_adapters.shepherd import ShepherdAdapter
    work = tmp_path/'work'
    work.mkdir()
    adapter = ShepherdAdapter(str(tmp_path/'state'), str(work), EventBus())
    try:
        sid = adapter.create_session(opts={'active_engine':'pi'})['id']
        original = adapter.service.active(sid)['lease']
        cat = {'models':[{'id':'tiny', 'contextWindow':8192}]}
        adapter._remember_windows(sid, 'claude', cat)
        with patch.object(adapter, 'session_options', return_value={'model':'tiny'}), \
             patch.object(adapter._worker('claude'), 'options_catalog', side_effect=AssertionError('live probe')):
            with pytest.raises(Conflict, match='当前输入'):
                adapter.service.switch(sid, 'claude', work)
            assert adapter.service.active(sid)['lease'] == original
            adapter._remember_windows(sid, 'claude', {'models':[]})
            adapter._remember_windows('unrelated', 'claude', cat)
            target = adapter.service.switch(sid, 'claude', work)
            assert target['binding']['engine'] == 'claude'
            assert not target['state']['rounds']
            adapter._remember_windows(sid, 'claude', cat)
            with pytest.raises(Conflict, match='当前输入'):
                adapter._preflight_context(sid, adapter.service.connector(target['binding']), None)
            assert adapter.service.active(sid)['lease'] == target['lease']
    finally:
        adapter.shutdown()


def test_context_preflight_precedes_fence_and_all_source_checks_are_batched(tmp_path):
    s, c, lease = setup(tmp_path, 'pi')
    append_history(s, c, lease)
    def reject(sid, target, cancelled):
        assert s.active(sid)['lease'] == lease
        target.context({'model':'tiny', '_context_window':9000, '_current_tokens':2000,
                        '_context_admission':True}, read_only=True, cancelled=cancelled)
    s.context_preflight = reject
    with pytest.raises(Conflict, match='当前输入'):
        s.switch('admit', 'claude', tmp_path)
    assert s.active('admit')['lease'] == lease
    assert not s.coordinator.state('admit').get('pending_switch')
    seen = []
    original = ReadProjector.project
    def observe(self, *args, **kwargs):
        rows = original(self, *args, **kwargs)
        assert len(rows) <= 12
        seen.extend(row['seq'] for row in rows)
        return rows
    s.context_preflight = None
    with patch.object(ReadProjector, 'project', observe):
        active = s.switch('admit', 'claude', tmp_path)
    assert seen == list(range(1, 32)) * 2
    assert active['binding']['imported_through_seq'] == 31

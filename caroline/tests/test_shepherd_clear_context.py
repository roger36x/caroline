"""/clear appends a boundary: earlier turns stay readable but never reach a later turn."""
import json
from unittest import mock

import pytest

from engine_adapters.bus import EventBus
from engine_adapters.command_manifest import resolve
from engine_adapters.shepherd import ShepherdAdapter
from shepherd import journal_digest
from shepherd.coordinator import context_floor, digest
from shepherd.fork import copy_history
from shepherd.harness import ExecutionHarness
from shepherd.history_source import LedgerHistory
from shepherd.projector import ReadProjector
from shepherd.service import Service
from shepherd.source_resolver import SourceResolver
from shepherd.store import Conflict, InvalidState
from shepherd.unified_archive import _ArchiveConnections
from test_shepherd_unified_storage import ENGINES, JournalRunner

pytestmark = pytest.mark.usefixtures('skip_disk_sync')
OPTIONS = {'model': 'fixture', '_context_admission': True, '_context_window': 200000}


@pytest.fixture(autouse=True)
def close_archives():
    yield
    _ArchiveConnections.close_all()


def turn(service, sid, text, seq):
    active = service.active(sid)
    lease, connector = active['lease'], service.connector(active['binding'])
    public = [{'type': 'message', 'role': 'assistant',
               'content': [{'type': 'output_text', 'text': 'answer ' + text}]}]
    ExecutionHarness(service.coordinator, connector, JournalRunner(connector, public)).run(
        sid, lease_id=lease['lease_id'], generation=lease['generation'], prompt=text,
        attempt_id=f'attempt_{seq}', input_public=[{'type': 'message', 'role': 'user',
            'content': [{'type': 'input_text', 'text': 'ask ' + text}]}])
    return connector


def seeded(tmp_path, engine, *texts):
    service = Service(tmp_path / 'state', storage='unified')
    service.create('chat', engine, tmp_path)
    for seq, text in enumerate(texts, 1):
        connector = turn(service, 'chat', text, seq)
    return service, connector


def sent(connector, **options):
    """Everything context() would hand to the engine, as text."""
    _, checkpoint, rounds = connector.context({**OPTIONS, **options})
    return json.dumps([checkpoint, rounds], ensure_ascii=False)


@pytest.mark.parametrize('engine', ENGINES)
def test_next_turn_starts_empty_and_later_turns_accumulate(tmp_path, engine):
    service, connector = seeded(tmp_path, engine, 'OLD-1', 'OLD-2')
    assert 'OLD-1' in sent(connector)
    before = service.store.load_raw('chat')['turns']
    assert service.coordinator.clear_context('chat') == (2, True)
    assert service.coordinator.clear_context('chat') == (2, False)
    assert connector.context(dict(OPTIONS))[1:] == (None, [])
    turn(service, 'chat', 'NEW-3', 3)
    text = sent(connector)
    assert 'NEW-3' in text and 'OLD-' not in text
    state = service.store.load_raw('chat')
    assert state['turns'][:2] == before
    kept = ReadProjector(service.store, SourceResolver([connector])).project('chat')
    assert 'OLD-1' in json.dumps(kept)
    service.coordinator.clear_context('chat')
    assert connector.context(dict(OPTIONS))[1:] == (None, [])


@pytest.mark.parametrize('engine', ENGINES)
def test_earlier_checkpoint_is_never_adopted(tmp_path, engine):
    service, connector = seeded(tmp_path, engine, 'OLD-1')
    key, _, _ = connector.context(dict(OPTIONS))
    row = service.coordinator.state('chat')['rounds'][0]
    items = connector.encode({'round_id': 'x', 'offset': 1, 'entry_hash': 'a' * 64, 'public': [
        {'type': 'message', 'role': 'user', 'content': [{'type': 'input_text', 'text': 'OLD-CHECKPOINT'}]}]})
    payload = {'native': {'model': 'fixture', 'items': items} if engine == 'codex' else items,
               'source_hash': connector._checkpoint_boundary_hash(row)}
    connector.archive.checkpoint(key, turn_id=row['round_id'], through_seq=1, payload=payload)
    assert 'OLD-CHECKPOINT' in sent(connector)
    service.coordinator.clear_context('chat')
    cleared_key, checkpoint, rounds = connector.context(dict(OPTIONS))
    assert (checkpoint, rounds) == (None, [])
    assert cleared_key != key  # resident hosts are matched by this key
    # Even a row stored under the new key may not cover cleared turns.
    connector.archive.checkpoint(cleared_key, turn_id=row['round_id'], through_seq=1, payload=payload)
    assert connector.context(dict(OPTIONS))[1:] == (None, [])


@pytest.mark.parametrize('engine', ENGINES)
@pytest.mark.parametrize('window', [0, 32000])
def test_bounded_fallback_excerpts_only_turns_after_the_clear(tmp_path, engine, window):
    service, connector = seeded(tmp_path, engine, 'OLD-1', 'OLD-2')
    service.coordinator.clear_context('chat')
    for seq in range(3, 23):
        turn(service, 'chat', f'NEW-{seq} ' + 'filler text ' * 700, seq)
    _, checkpoint, rounds = connector.context({**OPTIONS, '_context_window': window})
    text = json.dumps([checkpoint, rounds])
    info = checkpoint['payload']['native']['degraded_context']
    assert 'NEW-22' in text and 'OLD-' not in text
    assert info['loaded_rounds'] + info['omitted_rounds'] == 20
    assert info.get('total_rounds', 20) == 20
    assert '(1-' not in text


def test_journal_entries_of_cleared_rounds_are_left_out():
    rows = [{'type': 'entry', 'id': f'e{seq}', 'ref': f'chat#{seq}', 'kind': '决定',
             'topic': f't{seq}', 'text': f'entry {seq}'} for seq in (1, 2, 3)]
    text, count = journal_digest.select(rows, 'chat', 3, 4000, after_seq=2)
    assert count == 1 and 'entry 3' in text and 'entry 2' not in text


def test_recap_of_the_finished_turn_survives_a_clear_right_after_it(tmp_path):
    service, connector = seeded(tmp_path, 'claude', 'OLD-1')
    service.coordinator.clear_context('chat')
    assert 'OLD-1' in sent(connector, _settled_view=True)
    turn(service, 'chat', 'NEW-2', 2)
    text = sent(connector, _settled_view=True)
    assert 'NEW-2' in text and 'OLD-1' not in text


def test_branches_keep_the_context_of_their_reply(tmp_path):
    service, _ = seeded(tmp_path, 'claude', 'OLD-1', 'OLD-2')
    service.coordinator.clear_context('chat')
    turn(service, 'chat', 'NEW-3', 3)
    for name, through, keep, floor in (('late', 3, False, 2), ('early', 1, False, 0),
                                       ('at_clear', 2, False, 0), ('child', 2, True, 2)):
        service.create(name, 'claude', tmp_path)
        copy_history(service, LedgerHistory(service, 'chat'), name, through, keep_last_clear=keep)
        assert context_floor(service.store.load_raw(name)) == floor, name


def test_boundary_is_refused_while_work_is_open_and_validated(tmp_path):
    service, _ = seeded(tmp_path, 'pi', 'OLD-1')
    lease = service.active('chat')['lease']
    service.coordinator.begin_round('chat', lease['lease_id'], lease['generation'], attempt_id='attempt_9')
    with pytest.raises(Conflict):
        service.coordinator.clear_context('chat')
    service.coordinator.cancel_reserved('chat', attempt_id='attempt_9')
    with pytest.raises(InvalidState):
        with service.store.change('chat') as state:
            state['context_clears'] = [5]


def test_manifest_offers_one_meaning_for_every_shepherd_engine():
    for engine in ('claude', 'codex', 'pi', 'antigravity', 'freehand'):
        rows = [r for r in resolve(engine=engine, shepherd=True, caps={'clear': True})['commands']
                if r['name'] == '/clear']
        assert [(r['transport'], r['description']) for r in rows] == [('endpoint', '清空上下文，保留聊天记录')]
        assert not [r for r in resolve(engine=engine, shepherd=True, caps={})['commands'] if r['name'] == '/clear']
    native = resolve(engine='claude', shepherd=False, caps={})['commands']
    assert next(r for r in native if r['name'] == '/clear')['transport'] == 'ui'


@pytest.fixture
def adapter(tmp_path):
    work = tmp_path / 'work'
    (work / 'prompts').mkdir(parents=True)
    (work / 'prompts/style.md').write_text('')
    bus = EventBus()
    ad = ShepherdAdapter(str(tmp_path / 'data'), str(work), bus)
    with mock.patch.object(ad, '_schedule_storage_promotion'), \
            mock.patch.object(ad, '_schedule_engine_prepare'):
        yield ad


def test_adapter_marks_the_chat_once_and_keeps_messages(adapter):
    sid = adapter.create_session(opts={'active_engine': 'claude', 'model': 'fixture'})['id']
    assert adapter.clear_context(sid) == {'ok': True, 'result': 'noop'}
    turn(adapter.service, sid, 'OLD-1', 100)
    old = [{'info': {'id': 'u', 'role': 'user', 'sessionID': sid, 'seq': 100},
            'parts': [{'type': 'text', 'text': 'ask'}]},
           {'info': {'id': 'a', 'role': 'assistant', 'sessionID': sid, 'seq': 100},
            'parts': [{'type': 'text', 'text': 'answer'}]}]
    adapter._rewrite_msgs(sid, msgs=old)
    with mock.patch.object(adapter.bus, 'publish') as publish:
        first, again = adapter.clear_context(sid), adapter.clear_context(sid)
    assert (first['result'], again['result']) == ('success', 'noop')
    assert first['messageID'] == again['messageID'] == 'msg_clear_1'
    assert [c.args[0]['type'] for c in publish.call_args_list].count('session.context_cleared') == 1
    messages = adapter.messages(sid)
    assert [m['parts'] for m in messages[:2]] == [m['parts'] for m in old]
    assert [m['info'].get('compact') for m in messages[2:]] == [{'trigger': 'clear'}]
    assert '没有可压缩' in adapter.compact_session_async(sid)['error']


def test_adapter_refuses_while_a_turn_holds_the_session(adapter):
    sid = adapter.create_session(opts={'active_engine': 'pi', 'model': 'fixture'})['id']
    turn(adapter.service, sid, 'OLD-1', 100)
    import threading
    guard = adapter._turn_locks.setdefault(sid, threading.Lock())
    with guard, pytest.raises(Conflict):
        adapter.clear_context(sid)
    assert context_floor(adapter.service.store.load_raw(sid)) == 0

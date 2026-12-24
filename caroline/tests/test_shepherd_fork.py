"""Shepherd fork preserves history, engine and independent ownership."""
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest import mock

from engine_adapters.bus import EventBus
from engine_adapters.shepherd import ShepherdAdapter
from shepherd.fork import copy_history
from shepherd.harness import ExecutionHarness
from shepherd.history_source import LedgerHistory
from shepherd.projector import ReadProjector
from shepherd.service import Service
from shepherd.source_resolver import SourceResolver
from shepherd.store import Conflict
from shepherd.unified_archive import UnifiedArchive, _ArchiveConnections
from test_shepherd_unified_storage import JournalRunner, ENGINES


class ForkHistory(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(_ArchiveConnections.close_all)
        self.root = Path(self.temp.name)
        self.service = Service(self.root / 'state', storage='unified')

    def turn(self, sid, engine, *, seq=1):
        active = self.service.active(sid)
        connector = self.service.connector(active['binding'])
        lease = active['lease']
        return ExecutionHarness(self.service.coordinator, connector, JournalRunner(connector)).run(
            sid, lease_id=lease['lease_id'], generation=lease['generation'],
            prompt='question', attempt_id=f'attempt_{seq}', input_public=[{
                'type': 'message', 'role': 'user', 'content': [
                    {'type': 'input_text', 'text': f'question {seq}'}]}])

    def project(self, sid):
        state = self.service.coordinator.state(sid)
        return ReadProjector(self.service.store, SourceResolver([
            self.service.connector(b) for b in state['bindings'].values()])).project(sid)

    def test_each_engine_branches_independently_and_continues_after_source_delete(self):
        for engine in ENGINES:
            with self.subTest(engine=engine):
                original, target = 'source_' + engine, 'fork_' + engine
                self.service.create(original, engine, self.root)
                self.turn(original, engine)
                before = self.service.store.load_raw(original)
                public = self.project(original)[0]['public']
                self.service.create(target, engine, self.root)
                copy_history(self.service, LedgerHistory(self.service, original), target, 1)
                self.assertEqual(before, self.service.store.load_raw(original))
                old = self.service.active(original)['binding']
                new = self.service.active(target)['binding']
                self.assertEqual(engine, new['engine'])
                self.assertNotEqual(old['native_session_id'], new['native_session_id'])
                self.assertNotEqual(old['ownership_nonce'], new['ownership_nonce'])
                from shepherd.physical_delete import mark_deleted, purge
                state = self.service.coordinator.tombstone_for_delete(original)
                state = self.service.store.load_raw(original, allow_deleted=True)
                mark_deleted(self.service.root, original)
                purge(self.service.root, original, state)
                self.assertEqual(public, self.project(target)[0]['public'])
                self.turn(target, engine, seq=2)
                self.assertEqual(2, len(self.project(target)))

    def test_history_cut_excludes_later_turns_and_can_be_forked_again(self):
        self.service.create('source', 'claude', self.root)
        self.turn('source', 'claude')
        self.turn('source', 'claude', seq=2)
        self.service.create('target', 'claude', self.root)
        copy_history(self.service, LedgerHistory(self.service, 'source'), 'target', 1)
        self.assertEqual(1, len(self.project('target')))
        self.assertNotIn('question 2', json.dumps(self.project('target')))
        self.service.create('nested', 'claude', self.root)
        copy_history(self.service, LedgerHistory(self.service, 'target'), 'nested', 1)
        self.assertEqual(self.project('target')[0]['public'], self.project('nested')[0]['public'])

    def test_tampered_snapshot_and_wrong_owner_are_rejected(self):
        self.service.create('source', 'pi', self.root)
        self.turn('source', 'pi')
        self.service.create('target', 'pi', self.root)
        copy_history(self.service, LedgerHistory(self.service, 'source'), 'target', 1)
        state = self.service.store.load_raw('target')
        binding = next(b for b in state['bindings'].values() if b['status'] == 'retired')
        wrong = {**binding, 'conversation_id': 'source'}
        with self.assertRaises(Conflict):
            self.service.connector(wrong)
        archive = UnifiedArchive(self.service.root, 'target')
        with archive.db() as db:
            db.execute("UPDATE fork_snapshots SET payload='{}'")
        with self.assertRaises(Conflict):
            self.project('target')

    def test_corrupt_source_never_becomes_trusted_snapshot(self):
        self.service.create('source', 'codex', self.root)
        self.turn('source', 'codex')
        archive = UnifiedArchive(self.service.root, 'source')
        with archive.db() as db:
            db.execute("UPDATE events SET payload='{}'")
        self.service.create('target', 'codex', self.root)
        with self.assertRaises(Conflict):
            copy_history(self.service, LedgerHistory(self.service, 'source'), 'target', 1)
        self.assertEqual([], self.service.store.load_raw('target')['turns'])

    def test_compression_checkpoint_is_independent_and_keeps_coverage(self):
        self.service.create('source', 'claude', self.root)
        self.turn('source', 'claude')
        old = self.service.store.load_raw('source')['turns'][0]
        archive = UnifiedArchive(self.service.root, 'source')
        payload = {'source_hash': old['source_hash'], 'through_seq': 1,
                   'native': [{'type': 'fixture', 'text': 'compressed memory'}]}
        archive.checkpoint('context', turn_id=old['turn_id'], through_seq=1, payload=payload)
        self.service.create('target', 'claude', self.root)
        copy_history(self.service, LedgerHistory(self.service, 'source'), 'target', 1)
        saved = UnifiedArchive(self.service.root, 'target').checkpoint('context')
        new = self.service.store.load_raw('target')['turns'][0]
        self.assertEqual('target:1', saved['turn_id'])
        self.assertEqual(payload['native'], saved['payload']['native'])
        self.assertEqual(new['source_hash'], saved['payload']['source_hash'])


class ForkFacade(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(_ArchiveConnections.close_all)
        self.root = Path(self.temp.name)
        workspace = self.root / 'work'; workspace.mkdir()
        (workspace / 'prompts').mkdir(); (workspace / 'prompts/style.md').write_text('')
        self.adapter = ShepherdAdapter(str(self.root / 'data'), str(workspace), EventBus())
        for name in ('_schedule_storage_promotion', '_schedule_engine_prepare'):
            patch = mock.patch.object(self.adapter, name); patch.start(); self.addCleanup(patch.stop)

    def seed(self, engine='claude', domain='', **opts):
        ad = self.adapter
        sid = ad.create_session(domain=domain,
            opts={'active_engine': engine, 'model': 'fixture', **opts})['id']
        active = ad.service.active(sid); lease = active['lease']
        connector = ad.service.connector(active['binding'])
        ExecutionHarness(ad.service.coordinator, connector, JournalRunner(connector)).run(
            sid, lease_id=lease['lease_id'], generation=lease['generation'],
            prompt='hello', attempt_id='attempt_100', input_public=[{
                'type': 'message', 'role': 'user', 'content': [{'type': 'input_text', 'text': 'hello'}]}])
        ad._rewrite_msgs(sid, msgs=[
            {'info': {'id': 'user', 'role': 'user', 'sessionID': sid, 'seq': 100},
             'parts': [{'type': 'text', 'text': 'hello'}]},
            {'info': {'id': 'assistant', 'role': 'assistant', 'sessionID': sid, 'seq': 100},
             'parts': [{'type': 'text', 'text': 'done'}]}])
        return sid

    def test_fork_retains_shepherd_engine_model_and_anchors_at_reply(self):
        ad = self.adapter
        for engine in ENGINES:
            with self.subTest(engine=engine):
                sid = self.seed(engine)
                row = ad.fork_session(sid, 'assistant')
                self.assertTrue(row['shepherd_mode'])
                self.assertEqual(engine, ad.selected_engine(row['id']))
                self.assertEqual(ad.session_options(sid), ad.session_options(row['id']))
                self.assertEqual(sid, row['forked_from'])
                self.assertEqual(['hello', 'done'], [m['parts'][0]['text'] for m in ad.messages(row['id'])])
                self.assertTrue(all(m['info']['sessionID'] == row['id'] for m in ad.messages(row['id'])))

    def test_temporary_assistant_copies_latest_verified_reply_and_only_model_preferences(self):
        ad = self.adapter
        work = self.root / 'parent-work'
        work.mkdir()
        note = work / 'existing.txt'
        note.write_text('untouched')
        cwd_patch = mock.patch('domains._ensure_domain_dir', return_value=str(work))
        cwd_patch.start()
        self.addCleanup(cwd_patch.stop)
        sid = self.seed('codex', 'as-parent', sandbox='danger-full-access',
                        runtime_roots=['/fixture/private'])
        original = ad.messages(sid)
        # A preview not tied to a durable completed turn must not become the anchor.
        messages = original + [
            {'info': {'id': 'later-user', 'role': 'user', 'seq': 101}, 'parts': []},
            {'info': {'id': 'unverified', 'role': 'assistant', 'seq': 101}, 'parts': []}]
        ad._rewrite_msgs(sid, msgs=messages)
        row = ad.fork_session(sid, assistant_parent='as-parent', assistant_child_name='界面检查')
        child = row['id']
        assert row['assistant_parent'] == row['domain'] == 'as-parent'
        assert json.loads(Path(ad.index_path).read_text())[child]['assistant_child_name'] == '界面检查'
        import term
        with mock.patch.object(term, '_shepherd', return_value=ad):
            rows = term._shepherd_space_sessions([], set(), static=True)
        assert next(r for r in rows if r['id'] == child)['assistant_child_name'] == '界面检查'
        assert not ad.rename_assistant_child(child, 'as-other', '错父')
        assert not ad.rename_assistant_child(sid, 'as-parent', '主会话')
        assert ad.rename_assistant_child(child, 'as-parent', '图标')
        assert json.loads(Path(ad.index_path).read_text())[child]['assistant_child_name'] == '图标'
        assert row['forked_at_message'] == 'assistant' and not row.get('shepherd_fork_pending')
        assert ad.selected_engine(child) == 'codex'
        assert ad.session_options(child)['model'] == 'fixture'
        assert not ad.session_options(child).get('runtime_roots')
        assert ad.session_options(child)['sandbox'] != 'danger-full-access'
        # A temporary assistant records journal entries, and nothing else.
        request_env = ad._recap_request_env(child)
        assert request_env['CAROLINE_TEMPORARY_ASSISTANT'] == ''
        assert request_env['CAROLINE_RECAP_REQUEST_PATH'] == ad._recap_request_env(sid)[
            'CAROLINE_RECAP_REQUEST_PATH'].replace(
                Path(ad._recap_request_path(sid)).name, Path(ad._recap_request_path(child)).name)
        with mock.patch('engine_adapters.recap.RecapMixin._recap_arm') as arm:
            ad._recap_arm(child, {})
            arm.assert_called_once_with(child, {})
        with mock.patch('engine_adapters.recap.RecapMixin._recap_journal') as legacy, \
                mock.patch('engine_adapters.recap.RecapMixin._recap_project_event') as project:
            ad._recap_journal(child, 3, '子助理进展')
            ad._recap_project_event(child, 3, {'task_changes': [{'task_id': 't', 'intent': 'complete'}]})
            legacy.assert_not_called(); project.assert_not_called()
            ad._recap_journal(sid, 3, '主助理进展')
            ad._recap_project_event(sid, 3, {})
            legacy.assert_called_once(); project.assert_called_once()
        assert json.loads(Path(ad.index_path).read_text())[child]['recap']['text'] == '子助理进展'
        assert ad._recap_workflow(child) == 'as-parent'
        assert ad._recap_ref(child, 1, {'_shepherd_source': {'state': {'committed_offset': 7}}}) == child + '#7'
        assert [m['info']['id'] for m in ad.messages(child)] == ['user', 'assistant']
        assert ad.service.active(sid)['binding']['native_session_id'] != ad.service.active(child)['binding']['native_session_id']
        # A sub-assistant can fork another sub-assistant under the same main assistant,
        # but cannot create an unparented ordinary branch or cross into another parent.
        assert not ad.can_fork_session(child)
        with self.assertRaises(Conflict):
            ad.fork_session(child, 'assistant')
        with self.assertRaises(Conflict):
            ad.fork_session(child, assistant_parent='as-other')
        chained = ad.fork_session(child, assistant_parent='as-parent', assistant_child_name='二次分支')
        sibling = chained['id']
        assert chained['assistant_parent'] == chained['domain'] == 'as-parent'
        assert chained['assistant_child_name'] == '二次分支'
        assert chained['forked_from'] == child
        assert ad.selected_engine(sibling) == 'codex'
        assert ad.session_options(sibling)['model'] == 'fixture'
        assert not ad.session_options(sibling).get('runtime_roots')
        assert ad.session_options(sibling)['sandbox'] != 'danger-full-access'
        assert ad.service.active(sibling)['binding']['native_session_id'] != ad.service.active(child)['binding']['native_session_id']
        assert [m['info']['id'] for m in ad.messages(sibling)] == ['user', 'assistant']
        with self.assertRaises(Conflict):
            ad.fork_session(sid, assistant_parent='as-other')
        assert not ad.move_session_domain(child, 'as-other')[0]
        ad.delete_session(child)
        assert child not in ad.index
        # The chained fork stays self-contained after its source sub-assistant is cleared.
        assert [m['info']['id'] for m in ad.messages(sibling)] == ['user', 'assistant']
        assert len(ad.service.store.load_raw(sibling)['turns']) == 1
        ad.delete_session(sibling)
        assert ad.messages(sid) == messages
        assert note.read_text() == 'untouched'

    def managed_parent(self, engine):
        """A settled parent bound to one managed connection, as chosen from the model menu."""
        import secrets
        from model_registry import default_registry
        env = mock.patch.dict('os.environ', {
            'CAROLINE_MODEL_SECRETS_PATH': str(self.root / 'vault' / 'test.json')})
        env.start(); self.addCleanup(env.stop)
        work = self.root / 'parent-work'; work.mkdir()
        cwd = mock.patch('domains._ensure_domain_dir', return_value=str(work))
        cwd.start(); self.addCleanup(cwd.stop)
        ad = self.adapter
        sid = self.seed(engine, 'as-parent')
        registry = default_registry(ad.data_home)
        service, protocol = (('anthropic', 'anthropic_messages') if engine == 'claude'
                             else ('openai', 'responses'))
        route = registry.create_connection(alias='one', service_id=service, engines=[engine],
            secret=secrets.token_hex(16), protocol=protocol, models=['managed-model'])['routes'][0]
        request = dict(operation_id='choose', engine=engine, model_source='managed',
                       expected_revision=0, route_id=route['route_id'], route_epoch=1)
        status, body = ad.update_model_selection(sid, request, registry=registry)
        assert status == 409   # existing history needs the user's consent
        status, _ = ad.update_model_selection(
            sid, {**request, 'confirmation': body['confirmation']}, registry=registry)
        assert status == 200
        return sid, registry

    def test_child_of_a_managed_parent_keeps_the_same_connection(self):
        """2026-12-23 用户实见：主助理用受管模型时，新建子助理被一律拒绝。"""
        for engine in ('claude', 'codex', 'pi'):
            with self.subTest(engine=engine):
                self.setUp()
                ad = self.adapter
                sid, _registry = self.managed_parent(engine)
                ad.index[sid]['engine_models'] = {engine: 'managed-model'}
                before = ad.model_selection_state(sid)
                child = ad.fork_session(sid, assistant_parent='as-parent', assistant_child_name='开发')['id']
                state = ad.model_selection_state(child)
                assert state == {'selection_revision': 1,
                                 'model_selections': {engine: before['model_selections'][engine]}}
                assert ad.model_selection_state(sid) == before
                saved = json.loads(Path(ad.index_path).read_text())[child]
                assert saved['model_selections'] == state['model_selections']
                assert not saved.get('selection_ops')
                # The managed model name must not leak into the native preferences.
                assert ad.session_options(child).get('model') != 'managed-model'
                dispatch = ad._managed_turn_dispatch(child, ad.service.active(child)['binding'], True)
                assert dispatch.model == 'managed-model'
                assert dispatch.selection.session_id == child
                assert [m['info']['id'] for m in ad.messages(child)] == ['user', 'assistant']
                sibling = ad.fork_session(child, assistant_parent='as-parent')['id']
                assert ad.model_selection_state(sibling) == state
                with self.assertRaisesRegex(Conflict, '未授权的原生账号'):
                    ad.fork_session(sid, 'assistant')
                assert not ad.can_fork_session(sid)

    def test_child_is_refused_when_the_parents_connection_cannot_be_kept(self):
        sid, registry = self.managed_parent('codex')
        ad = self.adapter
        ids = set(ad.index)
        with mock.patch.object(ad, 'selected_engine', return_value='pi'), \
                self.assertRaisesRegex(Conflict, '重新选择模型'):
            ad.fork_session(sid, assistant_parent='as-parent')
        registry.set_status(registry.public_catalog()[0]['connection_id'], 'paused', expected_revision=1)
        with self.assertRaisesRegex(Conflict, '连接当前不可用'):
            ad.fork_session(sid, assistant_parent='as-parent')
        assert set(ad.index) == ids

    def test_unfinished_fork_is_not_listed_and_is_purged_on_reopen(self):
        ad = self.adapter
        pending = ad.create_session(opts={'active_engine': 'claude'}, _shepherd_fork_pending=True)['id']
        assert all(row['id'] != pending for row in ad.list_sessions())
        reopened = ShepherdAdapter(ad.data_home, ad.workspace, EventBus())
        assert pending not in reopened.index
        assert reopened.service.store.load_raw(pending) is None

    def test_busy_and_missing_anchor_do_not_create_empty_sessions(self):
        ad = self.adapter; sid = self.seed()
        before = set(ad.index)
        lock = ad._turn_locks.setdefault(sid, threading.Lock())
        with lock, self.assertRaises(Conflict):
            ad.fork_session(sid, 'assistant')
        with self.assertRaises(Conflict):
            ad.fork_session(sid, 'missing')
        self.assertEqual(before, set(ad.index))

    def test_copied_attachment_survives_source_deletion(self):
        import base64
        ad = self.adapter; sid = self.seed()
        url = ad.asset_save(sid, base64.b64encode(b'fixture image').decode())
        messages = ad.messages(sid)
        messages[0]['parts'].append({'type': 'file', 'url': url})
        ad._rewrite_msgs(sid, msgs=messages)
        child = ad.fork_session(sid, 'assistant')['id']
        copied = ad.messages(child)[0]['parts'][-1]['url']
        self.assertTrue(copied.startswith(f'/session/{child}/asset/'))
        ad.delete_session(sid)
        path = ad.asset_path(child, copied.rsplit('/', 1)[1])
        self.assertEqual(b'fixture image', Path(path).read_bytes())

    def test_failure_removes_unpublished_child_and_its_snapshot(self):
        ad = self.adapter; sid = self.seed()
        before = set(ad.index)
        with mock.patch.object(ad, '_copy_fork_messages', side_effect=RuntimeError('fixture failure')):
            with self.assertRaisesRegex(RuntimeError, 'fixture failure'):
                ad.fork_session(sid, 'assistant')
        self.assertEqual(before, set(ad.index))
        self.assertEqual([sid], ad.service.store.conversation_ids())


class ForkFromNativeConversation(unittest.TestCase):
    """2026-12-24 用户实见：统一使用 Shepherd 之前建的助理不能新建子助理。"""
    setUp = ForkFacade.setUp

    def native(self, engine='claude', **opts):
        import engine_adapters
        work = self.root / 'parent-work'; work.mkdir(exist_ok=True)
        cwd = mock.patch('domains._ensure_domain_dir', return_value=str(work))
        cwd.start(); self.addCleanup(cwd.stop)
        cls = {'claude': 'ClaudeAdapter', 'codex': 'CodexAdapter', 'pi': 'PiAdapter',
               'antigravity': 'AntigravityAdapter'}[engine]
        owner = getattr(engine_adapters, cls)(self.adapter.data_home, self.adapter.workspace, EventBus())
        sid = owner.create_session('as-parent', opts={'model': 'fixture', **opts})['id']
        owner._rewrite_msgs(sid, msgs=self.turn(sid, 1) + self.turn(sid, 2))
        return owner, sid

    @staticmethod
    def turn(sid, n, **info):
        return [{'info': {'id': f'u{n}', 'role': 'user', 'sessionID': sid, 'seq': 1000 + n, 'at': n},
                 'parts': [{'type': 'text', 'text': f'question {n}'}]},
                {'info': {'id': f'a{n}', 'role': 'assistant', 'sessionID': sid, 'seq': 1000 + n,
                          'engine_sid': 'native-secret-handle', **info},
                 'parts': [{'type': 'reasoning', 'text': 'private thought'},
                           {'type': 'tool', 'tool': 'bash', 'state': {'status': 'completed', 'output': 'cut…'}},
                           {'type': 'text', 'text': f'answer {n}'}]}]

    def fork(self, owner, sid, name='检查'):
        return self.adapter.fork_session(sid, owner=owner, assistant_parent='as-parent',
                                         assistant_child_name=name)

    def test_child_carries_the_conversation_and_the_parent_is_untouched(self):
        ad = self.adapter
        for engine in ('claude', 'codex', 'pi', 'antigravity'):
            with self.subTest(engine=engine):
                owner, sid = self.native(engine)
                stored = Path(owner._msg_path(sid)).read_bytes(); index = json.dumps(owner.index)
                child = self.fork(owner, sid)['id']
                assert Path(owner._msg_path(sid)).read_bytes() == stored
                assert json.dumps(owner.index) == index and sid not in ad.index
                assert ad.selected_engine(child) == engine
                assert ad.session_options(child)['model'] == 'fixture'
                messages = ad.messages(child)
                assert [m['info']['id'] for m in messages] == ['u1', 'a1', 'u2', 'a2']
                assert 'native-secret-handle' not in json.dumps(messages)
                state = ad.service.store.load_raw(child)
                assert [t['outcome'] for t in state['turns']] == ['completed', 'completed']
                # What the engine is given: the words, and no invented tool evidence.
                connector = ad.service.connector(ad.service.active(child)['binding'])
                _, _, rounds = connector.context({'model': 'fixture', '_context_window': 128000})
                public = json.dumps([r['public'] for r in rounds])
                for text in ('question 1', 'answer 1', 'question 2', 'answer 2'):
                    assert text in public
                assert not any(text in public for text in ('private thought', 'cut…', 'function_call'))
                assert 'answer 2' in json.dumps([connector.encode(r) for r in rounds], default=str)
                # The child is an ordinary Shepherd sub-assistant from here on.
                sibling = ad.fork_session(child, assistant_parent='as-parent')['id']
                owner.delete_session(sid)
                assert len(ad.service.store.load_raw(sibling)['turns']) == 2
                assert [m['info']['id'] for m in ad.messages(sibling)] == ['u1', 'a1', 'u2', 'a2']

    def test_branch_ends_at_the_latest_completed_reply(self):
        owner, sid = self.native()
        rows = (self.turn(sid, 0)[1:]                       # its question was trimmed from the store
                + self.turn(sid, 1, terminal={'status': 'completed'})
                + self.turn(sid, 2, interrupted=True, local_only=True)
                + self.turn(sid, 3) + self.turn(sid, 4, failed=True))
        compact = {'info': {'id': 'c', 'role': 'user', 'compact': {'pre': 9}}, 'parts': []}
        owner._rewrite_msgs(sid, msgs=rows[:5] + [compact] + rows[5:])
        child = self.fork(owner, sid)
        assert child['forked_at_message'] == 'a3'
        assert [m['info']['id'] for m in self.adapter.messages(child['id'])] == [
            'u1', 'a1', 'u2', 'a2', 'c', 'u3', 'a3']
        assert [t['outcome'] for t in self.adapter.service.store.load_raw(child['id'])['turns']] == [
            'completed', 'interrupted', 'completed']

    def test_images_reach_the_model_and_other_files_are_named(self):
        import base64
        png = ('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk'
               '+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==')
        owner, sid = self.native()
        rows = self.turn(sid, 1)
        rows[0]['parts'] += [
            {'type': 'image', 'media_type': 'image/png', 'url': owner.asset_save(sid, png)},
            {'type': 'file', 'name': '说明.txt', 'url': owner.asset_save(sid, base64.b64encode(b'x').decode())}]
        owner._rewrite_msgs(sid, msgs=rows)
        child = self.fork(owner, sid)['id']
        ad = self.adapter
        projected = ReadProjector(ad.service.store, SourceResolver([ad.service.connector(b)
            for b in ad.service.store.load_raw(child)['bindings'].values()])).project(child)
        content = projected[0]['public'][0]['content']
        assert [c['type'] for c in content] == ['input_text', 'input_image', 'input_text']
        assert '说明.txt' in content[2]['text']
        assert ad.messages(child)[0]['parts'][1]['url'].startswith(f'/session/{child}/asset/')

    def test_refused_without_leaving_a_child(self):
        ad = self.adapter
        owner, sid = self.native()
        def refused(pattern, **kwargs):
            with self.assertRaisesRegex(Conflict, pattern):
                ad.fork_session(sid, owner=owner, **{'assistant_parent': 'as-parent', **kwargs})
            assert not ad.index
        with owner._turn_locks.setdefault(sid, threading.Lock()):
            refused('尚未结束')
        owner._live[sid] = {'seq': 1}
        refused('尚未结束')
        owner._live.clear()
        refused('不属于', assistant_parent='as-other')
        refused('只支持新建子助理', assistant_parent='', msg_id='a2')
        owner._rewrite_msgs(sid, msgs=self.turn(sid, 1)[:1])
        refused('还没有已完成的回复')

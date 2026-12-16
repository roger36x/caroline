"""Claude auto-update must not strand persisted Shepherd rounds."""
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'caroline/lib'))

from shepherd import Coordinator, ExecutionHarness, Store
from shepherd.claude_codec import CODEC_VERSION, SDK_VERSION, encode_rounds
from shepherd.claude_connector import ClaudeConnector, managed_claude_binary


class ClaudeVersionDrift(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.cwd = self.root / 'work'; self.cwd.mkdir()
        self.sdk = self.root / 'sdk'; self.sdk.mkdir()
        (self.sdk / 'package.json').write_text(json.dumps({'version': SDK_VERSION}))
        (self.sdk / 'sdk.mjs').write_text('export {};')
        self.latest = self.root / 'claude-latest'
        self.latest.write_text('#!/bin/sh\necho "2.1.269 (Claude Code)"\n'); self.latest.chmod(0o755)
        self.store = Store(self.root / 'state')
        self.coordinator = Coordinator(self.store)
        self.cid = 'conversation_version_drift'; self.coordinator.create(self.cid)
        self.native_sid = '11111111-2222-4333-8444-555555555555'
        self.binding_id = self.coordinator.bind(
            self.cid, 'claude', self.native_sid, native_cwd=str(self.cwd),
            connector_version=CODEC_VERSION, binding_id='binding_claude',
            ownership_nonce='nonce_claude')
        self.binding = self.coordinator.state(self.cid)['bindings'][self.binding_id]

    def connector(self, binary=None):
        return ClaudeConnector(self.binding, 'nonce_claude', store_root=self.root / 'state',
            sdk_root=self.sdk, claude_binary=str(binary or self.latest),
            node_binary=shutil.which('node'), ownership=self.coordinator.ownership)

    def test_managed_binary_honors_custom_data_home(self):
        pinned = self.root / 'custom-data' / 'claude' / 'versions' / '2.1.268'
        pinned.parent.mkdir(parents=True)
        pinned.write_text('#!/bin/sh\nexit 0\n'); pinned.chmod(0o755)
        with mock.patch.dict(os.environ, {'CAROLINE_DATA_HOME':str(self.root / 'custom-data')}):
            self.assertEqual(managed_claude_binary(), str(pinned))

    def test_default_connector_uses_current_cli_without_silently_downgrading(self):
        pinned = self.root / 'claude-pinned'
        pinned.write_text('#!/bin/sh\necho "2.1.268 (Claude Code)"\n'); pinned.chmod(0o755)
        with mock.patch('shepherd.claude_connector.managed_claude_binary', return_value=str(pinned)), \
             mock.patch('shepherd.claude_connector.cli_path.which', return_value=str(self.latest)):
            connector = ClaudeConnector(self.binding, 'nonce_claude',
                store_root=self.root / 'state', sdk_root=self.sdk,
                node_binary=shutil.which('node'), ownership=self.coordinator.ownership)
        self.assertEqual(connector.claude_binary, str(self.latest))
        self.assertFalse(connector.availability(self.sdk, connector.claude_binary,
                                                shutil.which('node'))['available'])  # Empty SDK has no capabilities.

    def test_persisted_source_allows_known_sessionless_internal_record(self):
        connector = self.connector()
        public = [
            {'type':'message','role':'user','content':[{'type':'input_text','text':'question'}]},
            {'type':'message','role':'assistant','content':[{'type':'output_text','text':'answer'}]},
        ]
        round_id = self.cid + ':1'
        rows = encode_rounds(self.binding, [{
            'round_id':round_id, 'offset':1, 'entry_hash':'1' * 64,
            'committed_at':10, 'public':public}])
        rows.insert(1, {'type':'file-history-snapshot', 'messageId':rows[0]['uuid'],
                        'snapshot':{}, 'isSnapshotUpdate':False})
        connector.native.append(rows, '')
        connector.receipts.write(self.binding, round_id, {
            'start_seq':0, 'end_seq':len(rows), 'terminal_uuid':rows[-1]['uuid'],
            'terminal_state':'completed', 'native_revision':connector.native.revision()})
        ref = {'kind':'native_round','engine':'claude','session_id':self.native_sid,
               'entry_id':round_id,
               'source_key':f'claude:{self.native_sid}:{round_id}'}
        self.assertEqual(connector.resolve_source(ref)['public'], public)

    def test_persisted_source_rejects_receipt_revision_mismatch(self):
        connector = self.connector()
        round_id = self.cid + ':1'
        rows = encode_rounds(self.binding, [{
            'round_id':round_id, 'offset':1, 'entry_hash':'1' * 64,
            'committed_at':10, 'public':[
                {'type':'message','role':'user','content':[{'type':'input_text','text':'question'}]},
                {'type':'message','role':'assistant','content':[{'type':'output_text','text':'answer'}]},
            ]}])
        connector.native.append(rows, '')
        connector.receipts.write(self.binding, round_id, {
            'start_seq':0, 'end_seq':len(rows), 'terminal_uuid':rows[-1]['uuid'],
            'terminal_state':'completed', 'native_revision':'0' * 64})
        ref = {'kind':'native_round','engine':'claude','session_id':self.native_sid,
               'entry_id':round_id,
               'source_key':f'claude:{self.native_sid}:{round_id}'}
        with self.assertRaisesRegex(Exception, 'Revision 不匹配'):
            connector.resolve_source(ref)

    def test_persisted_source_rejects_unknown_internal_record(self):
        connector = self.connector()
        round_id = self.cid + ':1'
        rows = encode_rounds(self.binding, [{
            'round_id':round_id, 'offset':1, 'entry_hash':'1' * 64,
            'committed_at':10, 'public':[
                {'type':'message','role':'user','content':[{'type':'input_text','text':'question'}]},
                {'type':'message','role':'assistant','content':[{'type':'output_text','text':'answer'}]},
            ]}])
        rows.insert(1, {'type':'future-semantic-record', 'payload':'must not be omitted'})
        connector.native.append(rows, '')
        connector.receipts.write(self.binding, round_id, {
            'start_seq':0, 'end_seq':len(rows), 'terminal_uuid':rows[-1]['uuid'],
            'terminal_state':'completed', 'native_revision':connector.native.revision()})
        ref = {'kind':'native_round','engine':'claude','session_id':self.native_sid,
               'entry_id':round_id,
               'source_key':f'claude:{self.native_sid}:{round_id}'}
        with self.assertRaisesRegex(Exception, '未知内部条目'):
            connector.resolve_source(ref)

    def test_resident_stop_hook_summary_uses_record_kind_not_writer_version(self):
        connector=self.connector()
        row={'type':'system','subtype':'stop_hook_summary','version':'2.1.268',
             'sessionId':self.native_sid,'uuid':'stop-summary','parentUuid':'answer',
             'cwd':str(self.cwd),'hookCount':1,'hookErrors':[]}
        connector._validate_source_entries([row],production=True)
        connector._validate_source_entries([{**row,'version':'9.9.9'}],production=True)

    def test_unreviewed_system_subtype_is_degraded_kept_and_reported(self):
        from shepherd.source_codec import claude_public
        from shepherd.unified_connector import UnifiedConnector
        connector=self.connector()
        row={'type':'system','subtype':'future-semantic','version':'9.9.9',
             'sessionId':self.native_sid,'uuid':'future','parentUuid':'answer',
             'cwd':str(self.cwd),'content':'unreviewed text','durationMs':12}
        connector._validate_source_entries([row],production=True)
        self.assertEqual(claude_public([row],version=2), [])
        expected=[{'engine':'claude','action':'degraded_unreviewed_entry',
                   'kind':'unreviewed/system/future-semantic','count':1}]
        self.assertEqual(connector.source_compatibility({'entries':[row]}), expected)
        self.assertEqual(UnifiedConnector.source_compatibility({
            'identity':{'engine':'claude'},
            'events':[{'type':'claude_entry','value':row}]}), expected)
        # Still isolated: foreign session, no/odd subtype, compaction markers, oversized.
        with self.assertRaisesRegex(Exception,'身份污染'):
            connector._validate_source_entries([{**row,'sessionId':'other'}],production=True)
        for changes in ({'subtype':None}, {'subtype':'Bad Subtype'}, {'subtype':7},
                        {'compactMetadata':{}}, {'isCompactSummary':True},
                        {'content':'x' * 70000}):
            with self.subTest(changes=changes):
                with self.assertRaisesRegex(Exception,'未知内部条目|压缩摘要没有匹配的边界'):
                    connector._validate_source_entries([{**row,**changes}],production=True)

    def test_resident_api_error_is_reviewed_internal_record(self):
        connector=self.connector()
        row={'type':'system','subtype':'api_error','version':'2.1.268',
             'sessionId':self.native_sid,'uuid':'api-error','parentUuid':'answer',
             'cwd':str(self.cwd),'level':'error','source':'api','retryAttempt':1,
             'maxRetries':5,'retryInMs':1000,'error':{'type':'overloaded_error'}}
        connector._validate_source_entries([row],production=True)

    def refusal_fallback_row(self, **changes):
        return {'type':'system','subtype':'model_refusal_fallback','version':'2.1.345',
                'sessionId':self.native_sid,'uuid':'fallback-note','parentUuid':'answer',
                'cwd':str(self.cwd),'isSidechain':False,'isMeta':False,
                'content':'Switched to another model.','level':'warning',
                'trigger':'refusal','direction':'retry','scope':'session',
                'originalModel':'model-a','fallbackModel':'model-b','requestId':'req_1',
                'apiRefusalCategory':'category','apiRefusalExplanation':None,
                'retractedMessageUuids':['retracted-reply'],
                'refusedUserMessageUuid':'question', **changes}

    def test_resident_refusal_fallback_is_reviewed_internal_record(self):
        connector=self.connector()
        row=self.refusal_fallback_row()
        connector._validate_source_entries([row],production=True)
        self.assertEqual(connector.source_compatibility({'entries':[row]}), [
            {'engine':'claude','action':'ignored_internal_entry',
             'kind':'system/model_refusal_fallback','count':1}])
        # Claude Code 2.1.345/2.1.348 omits retractedMessageUuids when no reply was persisted.
        no_retracted=self.refusal_fallback_row(version='2.1.348')
        no_retracted.pop('retractedMessageUuids')
        connector._validate_source_entries([no_retracted],production=True)
        self.assertEqual(connector.source_compatibility({'entries':[no_retracted]}), [
            {'engine':'claude','action':'ignored_internal_entry',
             'kind':'system/model_refusal_fallback','count':1}])
        for changes in ({'retractedMessageUuids':None}, {'fallbackModel':''},
                        {'content':{'text':'nested'}}, {'direction':7},
                        {'retractedMessageUuids':[{'uuid':'retracted-reply'}]}):
            with self.assertRaisesRegex(Exception,'拒答换模型记录形状不受支持'):
                connector._validate_source_entries(
                    [self.refusal_fallback_row(**changes)],production=True)

    def test_refusal_fallback_rejects_source_that_still_holds_retracted_reply(self):
        connector=self.connector()
        retracted={'type':'assistant','uuid':'retracted-reply','sessionId':self.native_sid,
                   'message':{'role':'assistant','content':[{'type':'text','text':'withdrawn'}]}}
        with self.assertRaisesRegex(Exception,'仍含已撤回的回复'):
            connector._validate_source_entries(
                [retracted,self.refusal_fallback_row()],production=True)

    def test_fallback_routing_block_is_validated_and_left_out_of_projection(self):
        from shepherd.source_codec import claude_public
        from shepherd.store import InvalidState
        entry=lambda block:{'type':'assistant','message':{'role':'assistant','content':[block]}}
        routing={'type':'fallback','from':{'model':'model-a'},'to':{'model':'model-b'}}
        self.assertEqual(claude_public(
            [entry(routing),entry({'type':'text','text':'answer'})],version=2),
            [{'type':'message','role':'assistant',
              'content':[{'type':'output_text','text':'answer'}]}])
        for block in ({**routing,'text':'smuggled'}, {**routing,'to':{'model':7}},
                      {**routing,'from':{'model':'model-a','note':'x'}}, {'type':'fallback'}):
            with self.assertRaisesRegex(InvalidState,'fallback block 形状无效'):
                claude_public([entry(block)],version=2)
        with self.assertRaisesRegex(InvalidState,'不可投影'):
            claude_public([{'type':'user','message':{'role':'user','content':[routing]}}],version=2)

    def test_persisted_source_read_ignores_newer_global_cli(self):
        connector = self.connector()
        public = [
            {'type':'message','role':'user','content':[{'type':'input_text','text':'question'}]},
            {'type':'message','role':'assistant','content':[{'type':'output_text','text':'answer'}]},
        ]
        round_id = self.cid + ':1'
        rows = encode_rounds(self.binding, [{
            'round_id':round_id, 'offset':1, 'entry_hash':'1' * 64,
            'committed_at':10, 'public':public}])
        connector.native.append(rows, '')
        connector.receipts.write(self.binding, round_id, {
            'start_seq':0, 'end_seq':len(rows), 'terminal_uuid':rows[-1]['uuid'],
            'terminal_state':'completed', 'native_revision':connector.native.revision()})
        ref = {'kind':'native_round','engine':'claude','session_id':self.native_sid,
               'entry_id':round_id,
               'source_key':f'claude:{self.native_sid}:{round_id}'}
        self.assertEqual(ClaudeConnector.availability(
            self.sdk, str(self.latest), shutil.which('node'))['reason'], 'claude_protocol_incompatible')
        self.assertEqual(connector.resolve_source(ref)['public'], public)

    def test_source_persisted_recovery_commits_without_runner_rerun(self):
        connector = self.connector()
        public = [
            {'type':'message','role':'user','content':[{'type':'input_text','text':'question'}]},
            {'type':'message','role':'assistant','content':[{'type':'output_text','text':'answer'}]},
        ]
        lease = self.coordinator.acquire(self.cid, self.binding_id,
                                          ownership_nonce='nonce_claude')
        inflight = self.coordinator.begin_round(
            self.cid, lease['lease_id'], lease['generation'], attempt_id='attempt_drift')
        rows = encode_rounds(self.binding, [{
            'round_id':inflight['round_id'], 'offset':inflight['offset'],
            'entry_hash':'1' * 64, 'committed_at':10, 'public':public}])
        connector.native.append(rows, '')
        connector.receipts.write(self.binding, inflight['round_id'], {
            'start_seq':0, 'end_seq':len(rows), 'terminal_uuid':rows[-1]['uuid'],
            'terminal_state':'completed', 'native_revision':connector.native.revision()})
        ref = {'kind':'native_round','engine':'claude','session_id':self.native_sid,
               'entry_id':inflight['round_id'],
               'source_key':f'claude:{self.native_sid}:{inflight["round_id"]}'}
        self.coordinator.source_persisted(
            self.cid, lease['lease_id'], lease['generation'], attempt_id='attempt_drift',
            source=ref, native_revision=connector.native.revision(), terminal_state='completed')
        runner = mock.Mock()
        row = ExecutionHarness(self.coordinator, connector, runner).recover(
            self.cid, lease_id=lease['lease_id'], generation=lease['generation'])
        runner.run.assert_not_called()
        self.assertEqual(row['offset'], 1)
        self.assertIsNone(self.coordinator.state(self.cid)['inflight'])


if __name__ == '__main__': unittest.main()

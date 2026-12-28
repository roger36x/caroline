"""Independent Shepherd branches from verified, settled history.

Snapshots are explicitly public history, never fabricated native execution
evidence. The new Producer has a fresh native identity and no inherited grants.
"""
import copy
import time
import uuid

from .coordinator import digest
from .projector import ReadProjector
from .source_resolver import SourceResolver
from .store import Conflict, InvalidState
from .turn_inputs import TurnInputs
from .turn_state import turn_hash
from .unified_archive import UnifiedArchive

CODEC = 'fork-snapshot-v1'


class ForkConnector:
    def __init__(self, binding, *, store_root, ownership):
        self.binding = dict(binding)
        self.engine = binding['engine']
        self.native_session_id = binding['native_session_id']
        self.ownership = ownership
        self.archive = UnifiedArchive(store_root, binding['conversation_id'])
        self.ownership.verify(binding, binding['ownership_nonce'])

    def reference(self, turn_id):
        return {'kind': 'fork_snapshot', 'engine': self.engine,
                'session_id': self.native_session_id, 'entry_id': turn_id,
                'source_key': f'{self.engine}:{self.native_session_id}:{turn_id}'}

    def resolve_source(self, reference, **_kwargs):
        self.ownership.verify(self.binding, self.binding['ownership_nonce'])
        if reference != self.reference(reference.get('entry_id')):
            raise Conflict('Shepherd fork source identity mismatch')
        source = self.archive.fork_snapshot(self.binding, reference['entry_id'])
        return {'source': source, 'public': copy.deepcopy(source['public'])}


def copy_history(service, source, target_id, through_seq, *, keep_last_clear=False):
    """Copy a ``history_source`` into a new, unpublished Conversation.

    The caller holds the source's guards; the source itself is only read.
    A branch taken at a reply keeps the context that reply had, so a clear issued
    right after it is dropped; ``keep_last_clear`` continues the current context.
    """
    source.open()
    if type(through_seq) is not int or not 1 <= through_seq <= len(source):
        raise InvalidState('Shepherd 分支消息边界无效')
    target = service.store.load_raw(target_id)
    if (not target or target['turns'] or target.get('active_turn')
            or not target.get('active_binding_id') or source.conversation_id == target_id):
        raise Conflict('Shepherd 分支目标必须是独立空会话')
    producer = target['bindings'][target['active_binding_id']]
    if not producer['connector_version'].startswith('unified-v1:'):
        raise Conflict('Shepherd 分支需要统一存储')
    archive = UnifiedArchive(service.root, target_id)
    bindings, turns, binding_ids = {}, [], []
    try:
        # Bounded source reads; each source verifies a turn before returning it.
        for start in range(1, through_seq + 1, ReadProjector.BATCH_TURNS):
            for entry in source.read(start, min(through_seq, start + ReadProjector.BATCH_TURNS - 1)):
                seq = len(turns) + 1; turn_id = f'{target_id}:{seq}'
                if entry.engine not in bindings:
                    bid = 'fbind_' + uuid.uuid4().hex
                    binding = {**copy.deepcopy(producer), 'binding_id': bid,
                        'engine': entry.engine, 'native_session_id': str(uuid.uuid4()),
                        'ownership_nonce': uuid.uuid4().hex, 'connector_version': CODEC,
                        'status': 'retired', 'native_revision': '',
                        'imported_through_seq': 0, 'imported_turn_hash': '',
                        'base_checkpoint_id': '', 'created_at': time.time()}
                    binding['native_locator'] = binding['native_session_id']
                    service.coordinator.ownership.issue(binding)
                    binding_ids.append(bid); bindings[entry.engine] = binding
                binding = bindings[entry.engine]
                row = {**entry.record, 'seq': seq, 'turn_id': turn_id,
                       'producer_binding_id': binding['binding_id']}
                if entry.public is not None:
                    payload = {'codec': CODEC, 'identity': archive.identity(binding),
                        'turn_id': turn_id, 'origin': {
                            'conversation_id': source.conversation_id, **entry.origin},
                        'public': entry.public}
                    archive.fork_snapshot(binding, turn_id, payload=payload)
                    ref = ForkConnector(binding, store_root=service.root,
                        ownership=service.coordinator.ownership).reference(turn_id)
                    row.update(source_ref=ref, source_key=ref['source_key'],
                               source_hash=digest(payload))
                elif entry.trusted_input is not None:
                    row['input_ref'] = TurnInputs(service.root).write(
                        target_id, turn_id, entry.trusted_input)
                row['turn_hash'] = turn_hash(row)
                turns.append(row)
        # Retain compression; never copy a checkpoint beyond the selected reply.
        for saved in source.checkpoints(through_seq):
            covered = turns[saved['through_seq'] - 1]
            archive.checkpoint(saved['context_key'], turn_id=covered['turn_id'],
                through_seq=saved['through_seq'],
                payload={**copy.deepcopy(saved['payload']), 'source_hash': covered['source_hash']})
        revision = turns[-1]['turn_hash']
        archive.advance(producer['binding_id'], through_seq, revision, '')
        with service.store.change(target_id) as state:
            if state['turns'] or state.get('active_turn') or state.get('pending_switch'):
                raise Conflict('Shepherd 分支目标已改变')
            state['turns'] = turns
            clears = [seq for seq in source.clears(through_seq) if seq < through_seq or keep_last_clear]
            if clears:
                state['context_clears'] = clears
            state['bindings'].update({b['binding_id']: b for b in bindings.values()})
            state['bindings'][producer['binding_id']].update(
                imported_through_seq=through_seq, imported_turn_hash=revision,
                native_revision=revision)
            state['audit_events'].append({'kind': 'conversation_forked',
                'source_conversation_id': source.conversation_id, 'through_seq': through_seq,
                'source_turn_hash': entry.origin.get('turn_hash', ''),
                'at': time.time()})
        # A fork must remain usable with only its own sources.
        verifier = ReadProjector(service.store, SourceResolver([
            service.connector(b) for b in service.store.load_raw(target_id)['bindings'].values()
        ]))
        for start in range(1, through_seq + 1, ReadProjector.BATCH_TURNS):
            verifier.project(target_id, start,
                min(through_seq, start + ReadProjector.BATCH_TURNS - 1))
        return {'through_seq': through_seq, 'turn_id': turns[-1]['turn_id']}
    except Exception:
        # The adapter deletes the unpublished target including its archive.
        # Receipts issued before publication are not yet in its state manifest.
        for bid in binding_ids:
            service._rollback_binding(bid)
        raise

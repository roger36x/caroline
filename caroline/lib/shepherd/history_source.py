"""Where a branch reads its history from.

``fork.copy_history`` depends only on this interface:

``conversation_id``  identity recorded in the snapshot's origin
``open()``           check that the source is settled; called under its turn guard
``__len__()``        number of settled turns
``read(start, end)`` ``Entry`` rows for the inclusive 1-based range
``clears(end)``      turns after which the user cleared the context, up to *end*
``checkpoints(end)`` verified compression checkpoints covering at most *end* turns

A source is never written to. Adding another kind of history means adding a
class here, not another case in the copy.
"""
import copy
from dataclasses import dataclass, field

from .coordinator import digest, estimate_tokens
from .projector import ReadProjector
from .source_resolver import SourceResolver
from .store import Conflict
from .turn_inputs import TurnInputs
from .unified_archive import UnifiedArchive


@dataclass
class Entry:
    engine: str
    record: dict                      # turn fields that do not depend on the target
    public: list = None               # None when the source marks the turn as omitted
    origin: dict = field(default_factory=dict)
    trusted_input: list = None        # user input kept for an omitted turn


class LedgerHistory:
    """A Shepherd Conversation: every turn is verified against its ledger."""

    def __init__(self, service, conversation_id):
        self.service = service
        self.conversation_id = conversation_id
        self._state = None

    def open(self):
        state = self.service.store.load_raw(self.conversation_id)
        if (not state or state.get('active_turn') or state.get('pending_switch')
                or state.get('legacy_recoveries') or not state.get('active_binding_id')):
            raise Conflict('Shepherd 会话仍在执行、切换或恢复，暂不能分支')
        self._state = state
        self._projector = ReadProjector(self.service.store, SourceResolver([
            self.service.connector(binding) for binding in state['bindings'].values()]))
        return self

    def __len__(self):
        return len(self._state['turns'])

    def clears(self, end):
        return [seq for seq in self._state.get('context_clears') or () if seq <= end]

    def read(self, start, end):
        default = self._state['bindings'][self._state['active_binding_id']]['engine']
        for row in self._projector.project(self.conversation_id, start, end):
            old = self._state['turns'][row['seq'] - 1]
            entry = Entry((old.get('source_ref') or {}).get('engine') or default, copy.deepcopy(old))
            entry.record.pop('input_ref', None)
            entry.origin = {key: old[key] for key in (
                'turn_id', 'turn_hash', 'source_hash', 'public_hash') if key in old}
            if old['history_state'] == 'available':
                entry.public = row['public']
            elif old.get('input_ref'):
                entry.trusted_input = TurnInputs(self.service.root).read(old['input_ref'])
            yield entry

    def checkpoints(self, end):
        archive = UnifiedArchive(self.service.root, self.conversation_id)
        if not archive.path.exists():
            return
        turns = self._state['turns']
        for saved in archive.checkpoint_candidates():
            through = saved['through_seq']
            if type(through) is not int or not 1 <= through <= end:
                continue
            old = turns[through - 1]
            if old['outcome'] != 'completed' or old['history_state'] != 'available':
                continue
            if (saved['turn_id'] != old['turn_id']
                    or saved['payload'].get('source_hash') != old['source_hash']):
                raise Conflict('Shepherd 分支检查点来源不匹配')
            yield saved


class TranscriptHistory:
    """Settled turns of a conversation still owned by a native engine.

    Caroline keeps only its own message projection of these. Tool output there
    is shortened for display, so it is not offered as execution evidence: only
    what the user sent and what the assistant wrote becomes history.
    """

    def __init__(self, conversation_id, engine, turns):
        self.conversation_id = conversation_id
        self.engine = engine
        self._turns = list(turns)     # {'seq', 'outcome', 'input', 'reply', 'settled_at'}

    def open(self):
        return self

    def __len__(self):
        return len(self._turns)

    def read(self, start, end):
        for turn in self._turns[start - 1:end]:
            public = [
                {'type': 'message', 'role': 'user', 'content': copy.deepcopy(turn['input'])},
                {'type': 'message', 'role': 'assistant', 'content': [
                    {'type': 'output_text', 'text': turn['reply'] or '[本轮没有文字回复]'}]}]
            yield Entry(self.engine, {
                'kind': 'user_turn', 'producer_generation': 0, 'phase': 'settled',
                'outcome': turn['outcome'], 'history_state': 'available',
                'public_hash': digest(public), 'native_revision': '',
                'estimated_tokens': estimate_tokens(public), 'unfinished_tool_ids': [],
                'recovery_reason': '', 'attempt_id': f"attempt_{turn['seq']}",
                'settled_at': turn['settled_at']}, public,
                {'kind': 'native_transcript', 'turn_id': str(turn['seq']), 'public_hash': digest(public)})

    def clears(self, end):
        return []

    def checkpoints(self, end):
        return ()

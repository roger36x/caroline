"""Paired, isolated WKWebView filter experiment. Compare the final answer, not just the receipt."""
import json
import time


def run_filters(rt, lease, exchange, rounds, summary, negative_rounds=1):
    sid = 'fixture'
    results = {'separate': [], 'combined': []}
    serial = 0
    mismatch = ('replace', 'root-swap', 'duplicate', 'hash-change', 'covered-page')
    immediate = ('option-swap', 'reset')
    repeats = ('stale', 'replace', 'root-swap')

    def trial(mode, scenario):
        nonlocal serial
        serial += 1
        exchange(scenario, 'prepared')
        start = time.monotonic()
        seen = []

        def finish(op):
            if op['status'] == 'waiting_user':
                raise RuntimeError('unexpected approval requirement')
            reply = rt.wait_operation(op['id'], 10, sid)
            seen.append(reply)
            expected_error = ('filter_precondition_failed' if scenario == 'stale' else
                              'filter_context_changed' if scenario in mismatch else
                              'select_state_not_reached' if scenario in immediate else None)
            if reply['status'] != 'succeeded' and not (op['name'] == 'select' and reply['error'] == expected_error):
                raise RuntimeError((scenario, reply['status'], reply['error'][:80]))
            return reply

        doc = finish(rt.inspect(lease, sid))['output']
        node, = [n for n in doc['nodes'] if n['tag'] == 'select']
        request = {'node_id': node['node_id'], 'value': 'month',
                   'wait_for': {'selector': '#results', 'state': 'visible', 'timeout_ms': 3000}}
        preview = {'scope': '#results', 'max_nodes': 1 if scenario == 'overflow' else 12}
        action = rt.act(lease, sid, 'select', request, doc['observation_version'], 'sample-' + str(serial),
                        observe_after=preview if mode == 'combined' else None)
        reply = finish(action)
        output = reply['output'] or {}
        if scenario == 'stale':
            if reply['error'] != 'filter_precondition_failed':
                raise RuntimeError('old result was accepted')
            exchange('report', '0:old:false')
            return
        if scenario in immediate:
            if reply['status'] != 'failed' or not output.get('action_executed') or output.get('effect_verified'):
                raise RuntimeError(('immediate reset was accepted', scenario))
            exchange('report', '1:old:false' if scenario == 'reset' else '1:month:false')
            return
        if scenario in mismatch:
            if (reply['status'] != 'failed' or output.get('condition_met') or not output.get('action_executed')
                    or output.get('action_output', {}).get('effect_verified') is not False):
                raise RuntimeError('replacement not fenced')
        elif not output.get('action_executed') or not output.get('condition_met'):
            raise RuntimeError('action or visibility missing')
        if scenario != 'normal':
            expected = ('scope_truncated' if scenario == 'overflow' else
                        'scope_changed' if scenario in mismatch else 'scope_unsafe')
            if 'observation' in output or output.get('observation_error') != expected or not output['requires_reinspect']:
                raise RuntimeError((scenario, output.get('observation_error')))
            # Replacement creates a fresh select with the default option, not the old selection.
            actual = exchange('report')
            expected_state = '1:old:false' if scenario == 'replace' else '1:month:false'
            if actual != expected_state:
                raise RuntimeError(('filter state mismatch', scenario))
            return
        if mode == 'combined':
            observation = output.get('observation') or {}
            if observation.get('observation_version') != reply['after_version']:
                raise RuntimeError(('invalid preview', output.get('observation_error')))
            buttons = observation['buttons']
        else:
            full = finish(rt.inspect(lease, sid))['output']
            buttons = [{'name': n['name'], 'disabled': n['states']['disabled']} for n in full['nodes']
                       if n['tag'] == 'button' and n['name'] != 'Outside scope']
        elapsed = round((time.monotonic() - start) * 1000)
        if buttons != [{'name': 'View details', 'disabled': False}, {'name': 'Archive', 'disabled': True}]:
            raise RuntimeError('wrong result controls')
        exchange('report', '1:month:false')
        results[mode].append({'wall_ms': elapsed, 'reads': len(seen) - 1,
                              'bytes': sum(len(json.dumps(x, ensure_ascii=False).encode()) for x in seen)})

    for i in range(rounds):
        for mode in (('separate', 'combined') if i % 2 == 0 else ('combined', 'separate')):
            trial(mode, 'normal')
    checks = []
    singles = ('overflow', 'private', 'duplicate', 'long-label', 'occluded', 'covered-page', 'option-swap', 'reset', 'hash-change')
    for scenario in singles:
        trial('combined', scenario)
    for i in range(negative_rounds):
        for scenario in repeats:
            trial('combined', scenario)
        if i % 10 == 0 or i == negative_rounds - 1:
            checks.append(int(exchange('node-count')))
            if not 1 <= checks[-1] <= 10:
                raise RuntimeError(('unexpected retained references', checks))
            print('filter safety', i + 1, 'node references', checks[-1], flush=True)
    for mode, rows in results.items():
        print('filter', mode, len(rows), json.dumps(summary(rows)), flush=True)
    print('negative cases', len(singles) + len(repeats) * negative_rounds, 'passed', flush=True)

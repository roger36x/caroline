"""Three same-origin anonymous sessions. Run via bench_app_control.py --isolation on macOS."""
import json
import time

# Each tab writes the SAME keys. Only boolean verdicts leave the local fixture.
PAGE = b'''<!doctype html><input id="entry"><script>
const owner = location.search.slice(1), field = document.getElementById('entry');
const clean = !document.cookie && !localStorage.length && !sessionStorage.length;
localStorage.marker = sessionStorage.marker = owner;
document.cookie = 'marker=' + owner + '; SameSite=Strict; Path=/';
document.title = 'fixture-' + owner;
document.body.style.backgroundColor = {a:'#ff0000',b:'#00ff00',c:'#0000ff'}[owner];
let trusted = 0;
field.addEventListener('keydown', e => { if (e.isTrusted && e.key === owner) trusted++; });
window.verify = (expected,count) => clean && owner === expected && document.cookie === 'marker=' + owner
  && localStorage.marker === owner && sessionStorage.marker === owner
  && field.value === owner.repeat(count) && trusted === count;
</script>'''


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def until(check, reason):
    deadline = time.monotonic() + 5
    while not check():
        require(time.monotonic() < deadline, reason)
        time.sleep(.05)


def run_isolation(rt, exchange, rounds, port, counts, wake, summary):
    from PIL import Image
    from app_control.runtime import AppControlError
    owners = 'abc'
    urls = {k: f'http://127.0.0.1:{port}/fixture?{k}' for k in owners}
    finished, denied = set(), 0

    def batch(order, submit):
        pending = {k: submit(k) for k in order}
        results = {}
        for k, op in pending.items():
            result = rt.wait_operation(op['id'], 12, k)
            require(result['status'] == 'succeeded', (k, op['name'], result['status'], result['error'][:60]))
            require(result['resource_id'] == op['resource_id'] and result['session_id'] == k
                    and result['id'] not in finished, 'wrong or repeated receipt')
            finished.add(result['id'])
            results[k] = result
        return results

    def reject(code, fn, *args):
        nonlocal denied
        try:
            fn(*args)
        except AppControlError as exc:
            require(exc.code == code, (fn.__name__, exc.code))
            denied += 1
            return
        raise RuntimeError('unexpected access: ' + fn.__name__)

    opened = batch(owners, lambda k: rt.open_tab(k, 'browser', urls[k]))
    leases = {k: opened[k]['lease_id'] for k in owners}
    tabs = {k: opened[k]['resource_id'] for k in owners}
    require(len(set(tabs.values())) == len(set(leases.values())) == 3, 'shared lease or tab')

    def observe(order):
        docs = batch(order, lambda k: rt.inspect(leases[k], k))
        for k, op in docs.items():
            doc = op['output']
            require(doc['view_hidden'] and doc['settled'] and doc['nodes'] and doc['resource_id'] == tabs[k]
                    and doc['title'] == 'fixture-' + k and doc['url'] == urls[k], 'wrong document')
        return docs

    def verify(k, n):
        exchange(f'verify:{tabs[k]}:{k}:{n}', 'ok')

    def type_key(k, i, version):
        return rt.act(leases[k], k, 'type', {'selector': '#entry', 'text': k},
                      expected_version=version, idempotency_key=f'key-{i}')

    docs = observe(owners)
    shots = batch(owners, lambda k: rt.inspect(leases[k], k, 'screenshot'))
    for k in owners:
        verify(k, 0)
        with Image.open(shots[k]['output']['path']) as image:
            rgb = image.convert('RGB').getpixel((image.width // 2, image.height // 2))
            require(all(v > 210 if k == other else v < 45 for other, v in zip(owners, rgb)), 'wrong screenshot')
        for other in owners.replace(k, ''):
            reject(403, rt.claim, other, 'browser', tabs[k])
            reject(403, rt.inspect, leases[k], other)
            reject(403, rt.inspect, leases[k], other, 'screenshot')
            reject(403, rt.act, leases[k], other, 'type', {'selector': '#entry', 'text': other})
            reject(403, rt.heartbeat, leases[k], other)
            reject(403, rt.yield_lease, leases[k], other)
            reject(404, rt.receipt, shots[k]['id'], other)
            reject(404, rt.get_operation, docs[k]['id'], other)
            reject(404, rt.trace, docs[k]['id'], other)
    print('storage and screenshots OK; cross-session denials', denied, flush=True)
    initial = focus = int(exchange('focus'))
    require(initial > 0, 'initial foreground input failed')
    rows = []
    for i in range(rounds):
        order = owners[i % 3:] + owners[:i % 3]
        if i:
            docs = observe(order)
        actions = batch(order, lambda k: type_key(k, i, docs[k]['after_version']))
        for k in owners:
            verify(k, i + 1)
        after = int(exchange('focus'))
        require(after > focus, 'foreground input stalled or diverted')
        focus = after
        rows.append({'batch_ms': round(1000 * (max(a['finished_at'] for a in actions.values())
                                               - min(a['created_at'] for a in actions.values())))})
    print('triples', rounds, 'foreground keys', focus - initial, json.dumps(summary(rows)), flush=True)

    # One tab pauses. Others must keep working; the paused tab must re-observe on return.
    exchange('pause:' + tabs['a'], 'paused')
    until(lambda: rt.get_lease(leases['a'])['status'] == 'paused', 'pause not recorded')
    reject(409, type_key, 'a', 'paused', '')
    fresh = observe('bc')
    batch('bc', lambda k: type_key(k, rounds, fresh[k]['after_version']))
    verify('a', rounds)
    exchange('resume:' + tabs['a'], 'resuming')
    until(lambda: rt.get_lease(leases['a'])['status'] == 'active', 'resume not recorded')
    reject(409, type_key, 'a', 'unreviewed', '')
    fresh = observe('a')
    batch('a', lambda k: type_key(k, rounds, fresh[k]['after_version']))
    for k in owners:
        verify(k, rounds + 1)
        require([r['id'] for r in rt.resources(k)] == [leases[k]], 'foreign resource')
        events = rt.events_after(k, app_id='browser', limit=500)
        require({e['lease_id'] for e in events} == {leases[k]}, 'foreign event')
    require(int(exchange('focus')) > focus, 'foreground focus lost during handover')
    batch(owners, lambda k: rt.act(leases[k], k, 'close', {}, idempotency_key='close'))
    until(lambda: all(rt.get_lease(leases[k])['status'] == 'revoked' for k in owners), 'lease retained')
    require(counts.get('result') == len(finished) and counts.get('takeover') == 3, 'receipt count mismatch')
    require(bool(counts.get('wake')) == wake, 'wrong scheduler')
    state = []

    def cleaned():
        state[:] = [exchange('check')]
        return state[0] == 'clean:0'

    until(cleaned, ('view or control state retained', state))
    print('wake' if wake else 'timer', 'isolation OK; receipts', len(finished), 'denied', denied,
          'retained views=0', counts, flush=True)

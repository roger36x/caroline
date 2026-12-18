#!/usr/bin/env python3
"""Opt-in local macOS dispatch benchmark. Run with the test interpreter, never against an installed instance."""
import argparse
import http.server
import io
import json
import math
import os
from pathlib import Path
import secrets
import select
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[2]
NATIVE = ROOT / 'desktop/native'


def build(tmp, cycles=False):
    source = (NATIVE / 'main.swift').read_text(encoding='utf-8')
    # No applicationDidFinishLaunching or probe/update paths. Give the host a private
    # pipe for its one-time loopback connection, not the user's port or environment.
    source = source[:source.index('if runUpdateLaunchContractCheckIfRequested()')]
    for old, new in [('let PORT = 7865', 'let PORT = Int(readLine()!)!'),
                     ('let appControlToken = UUID().uuidString', 'let appControlToken = readLine()!')]:
        if source.count(old) != 1:
            raise RuntimeError('check shell fixture isolation')
        source = source.replace(old, new)
    fixture = ROOT / 'caroline/tests/fixtures/app_control_dispatch.swift'
    if cycles:
        fixture = fixture.with_name('app_control_cycles.swift')
        (tmp / 'app-browser.js').write_bytes((ROOT / 'frontend/app-browser.js').read_bytes())
        # Keep temporary browser lifecycle logs off the installed profile even if
        # Foundation derives the home directory from the password database.
        source = source.replace('NSHomeDirectory() + "/.local/share/caroline/data/app-control"',
                                'FileManager.default.currentDirectoryPath + "/logs"')
    (tmp / 'main.swift').write_text(source + fixture.read_text(encoding='utf-8'), encoding='utf-8')
    binary = tmp / 'shell'
    subprocess.run(['swiftc', str(tmp / 'main.swift'), str(NATIVE / 'native_control.swift'),
                    str(NATIVE / 'backend_supervisor.swift'), '-o', str(binary)], check=True, timeout=100)
    return binary


def summary(rows):
    def stats(key):
        vals = sorted(r[key] for r in rows)
        return [statistics.median(vals), vals[math.ceil(len(vals) * .95) - 1]]
    return {key: stats(key) for key in sorted(rows[0])}


def run(tmp, binary, rounds, wake, fault, idle=0, load=0, cold=False, cycles=0, slow_close=False,
        cancel_close=False, filters=False, negative_rounds=1, takeover=False, resume_early=False, isolation=False):
    label = fault or ('wake' if wake else 'timer')
    from app_control import api
    from app_control.runtime import AppControlRuntime
    from deskcfg import DATA_HOME
    if not Path(DATA_HOME).resolve().is_relative_to(binary.parent.resolve()):
        raise RuntimeError('benchmark requires a disposable data home')
    rt = AppControlRuntime(str(tmp / 'rt.sqlite3'), evidence_dir=str(tmp / 'ev'))
    api.runtime = lambda: rt
    api.HOST_TOKEN = secrets.token_hex(32)
    counts = {}
    drop = threading.Event()
    received = []
    target = None
    pauses = []
    pause_saved, resume_saved = threading.Event(), threading.Event()
    rt.NOTIFY_DELAY_S = 10 ** 6  # no user-facing approval notifications for the synthetic button

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send_json(self, value, code=200):
            if takeover and code == 200:
                if self.path == api.PREFIX + '/host/pause':
                    pause_saved.set()
                elif self.path == api.PREFIX + '/host/resume':
                    resume_saved.set()
                elif (value.get('operation') or {}).get('name') == 'select':
                    # The backend has claimed the input, but the shell has not received it yet.
                    started = time.monotonic()
                    exchange('pause-test', 'paused')
                    pauses.append({'stop_ms': round((time.monotonic() - started) * 1000, 3)})
                    if not pause_saved.wait(2):
                        raise RuntimeError('pause not recorded')
                    if resume_early:
                        exchange('resume-test', 'resuming')
                        if not resume_saved.wait(2):
                            raise RuntimeError('early resume not recorded')
            if getattr(self, 'lose_ack', False):
                self.close_connection = True
                drop.set()
                return
            data = json.dumps(value).encode()
            self.send_response(code)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            try:
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def do_GET(self):
            url = urlsplit(self.path)
            path = url.path.removeprefix(api.PREFIX + '/host/')
            if (cycles or isolation) and url.path == '/fixture' and self.command == 'GET':
                if isolation:
                    from app_control_isolation_probe import PAGE
                    html = PAGE
                else:
                    html = b'<title>fixture</title><button>OK</button>'
                self.send_response(200)
                self.send_header('Content-Type', 'text/html')
                self.send_header('Content-Length', str(len(html)))
                self.end_headers()
                self.wfile.write(html)
                return
            routes = ('next', 'result', 'wake', 'takeover') if cycles or isolation else ('next', 'result', 'wake')
            if takeover or isolation:
                routes += ('pause', 'resume')
            if path not in routes or url.path != api.PREFIX + '/host/' + path:
                self.send_error(404); return
            counts[path] = counts.get(path, 0) + 1
            if fault == 'unavailable' and path == 'wake':
                return self._send_json({'error': 'test_wait_unavailable'}, 503)
            if (slow_close or cancel_close) and path == 'result' and self.command == 'POST':
                raw = self.rfile.read(int(self.headers['Content-Length']))
                self.rfile = io.BytesIO(raw)
                message = json.loads(raw)
                if (message.get('output') or {}).get('action') == 'close':
                    if slow_close:
                        time.sleep(.35)
                    if cancel_close:
                        pending = rt.get_operation(message['operation_id'], 'fixture')
                        rt.revoke(pending['lease_id'], 'fixture_cancelled')
            if target and path == 'result' and self.command == 'POST':
                raw = self.rfile.read(int(self.headers['Content-Length']))
                self.rfile = io.BytesIO(raw)
                receipt = json.loads(raw)
                if receipt['operation_id'] == target:
                    received.append(receipt['ok'])
                    if fault == 'lost-result':
                        self.close_connection = True
                        drop.set()
                        return
                    self.lose_ack = True  # persist the receipt, disconnect before the HTTP reply
            query = url.query
            if fault == 'legacy' and path == 'next':
                query = query.replace('&scheduler=wake_v1', '')
            api.handle(self, url.path, query, self.command)

        do_POST = do_GET

    def claim(key):
        app = 'browser' if key in ('a', 'b') else 'desk'
        rt.offer(app, key, 'fixture', session_id='fixture')
        return rt.claim('fixture', app, key, ttl_seconds=900)['id']

    leases = {} if idle or cycles or isolation else {k: claim(k) for k in ('a', 'b')}
    def measure(keys):
        reads = {}
        for key in keys:
            op = rt.inspect(leases[key], 'fixture', 'surface' if key == 'd' else 'document')
            reads[key] = op['id']
        result = {}
        for key, ident in reads.items():
            op = rt.wait_operation(ident, 10, 'fixture')
            if op['status'] != 'succeeded':
                raise RuntimeError((key, op['status'], op['error'][:80]))
            out = op['output']
            timing = rt.trace(ident, 'fixture')['timing']
            timing['total_ms'] = round((op['finished_at'] - op['created_at']) * 1000)
            if key == 'd':
                if [v['id'] for v in out['items']] != ['home']:
                    raise RuntimeError('wrong desk surface')
            elif not (out.get('settled') and out['title'] == key and out['url'] == f'https://{key}.test/'
                      and out['resource_id'] == key and out['view_hidden'] and out['nodes']
                      and all(k in timing for k in ['settle_ms', 'adapter_ms', 'return_ms'])):
                raise RuntimeError('wrong page, missing timing or unstable document')
            result[key] = timing
        return result

    def exchange(text, expected=None):
        child.stdin.write(text + '\n'); child.stdin.flush()
        if not select.select([child.stdout], [], [], 15)[0]:
            raise RuntimeError('isolated shell timed out')
        result = child.stdout.readline().strip()
        if not result or expected is not None and result != expected:
            raise RuntimeError('isolated shell did not signal ' + str(expected))
        return result

    def check_takeover():
        for i in range(rounds):
            pause_saved.clear()
            resume_saved.clear()
            exchange('normal', 'prepared')
            measure('a')
            action = rt.act(leases['a'], 'fixture', 'select', {'selector': '#period', 'value': 'month'},
                            idempotency_key='takeover-' + str(i))
            saved = rt.wait_operation(action['id'], 8, 'fixture')
            state = exchange('report')
            if state != '0:old:true' or saved['error'] != 'human_intervention_reinspect_required':
                raise RuntimeError(('input after pause', i, state, saved['status'], saved['error'][:60]))
            if not resume_early:
                exchange('resume-test', 'resuming')
            if not resume_saved.wait(2) or not rt.get_lease(leases['a'])['needs_inspect']:
                raise RuntimeError('resume did not require review')
        if len(pauses) != rounds or counts.get('result') != 1 + 2 * rounds:
            raise RuntimeError('takeover sample count mismatch')
        print(label, 'takeover', rounds, 'early_resume=' + str(resume_early), 'changes=0', json.dumps(summary(pauses)), flush=True)

    def check_lost_receipt():
        nonlocal target
        def submit():
            return rt.act(leases['a'], 'fixture', 'click', {'selector': '#submit'}, idempotency_key='synthetic-once')
        op = submit()
        if op['status'] != 'waiting_user':
            raise RuntimeError('expected synthetic button approval')
        target = op['id']
        rt.approve(target, True, 'fixture')
        if not drop.wait(8):
            raise RuntimeError('missing simulated disconnection')
        saved = rt.wait_operation(target, 15, 'fixture')
        if fault == 'lost-result':
            if saved['error'] != 'operation_timeout' or saved['next_step'] != 'verify_outcome_do_not_replay':
                raise RuntimeError('missing unknown outcome')
        elif saved['status'] != 'succeeded':
            raise RuntimeError('committed receipt missing')
        if submit()['id'] != target:
            raise RuntimeError('duplicate operation created')
        measure('a')  # allow another dispatch cycle; read independently of the action
        exchange('clicks', '1')
        if received != [True] or rt.receipt(target, 'fixture') != saved:
            raise RuntimeError('unexpected duplicate or changed receipt')
        print(label, 'clicks=1 results=1', saved['status'], saved['next_step'], flush=True)

    def cycle_tabs():
        url = f'http://127.0.0.1:{server.server_port}/fixture'
        def finish(op):
            result = rt.wait_operation(op['id'], 10, 'fixture')
            if result['status'] != 'succeeded':
                raise RuntimeError(f"{op['name']}: {result['status']}, {result['error'][:60]}")
            return result
        for i in range(cycles):
            opened = finish(rt.open_tab('fixture', 'browser', url))
            lease = opened['lease_id']
            out = finish(rt.inspect(lease, 'fixture'))['output']
            if not (out['url'] == url and out['title'] == 'fixture' and out['nodes'] and out['settled']):
                raise RuntimeError('unexpected cycle document')
            exchange('track', 'tracked')
            close = rt.act(lease, 'fixture', 'close', {}, idempotency_key='close')
            if cancel_close:
                saved = rt.wait_operation(close['id'], 10, 'fixture')
                if saved['status'] != 'cancelled' or saved['error'] != 'lease_revoked:fixture_cancelled':
                    raise RuntimeError('missing cancelled receipt')
                time.sleep(.6)
                exchange('track', 'tracked')
                if counts.get('takeover') or counts.get('result') != 3:
                    raise RuntimeError('cancelled close dispatched or repeated')
                print('cancelled close: original tab retained', flush=True)
                return
            finish(close)
            deadline = time.monotonic() + 4
            while rt.get_lease(lease)['status'] != 'revoked':
                if time.monotonic() > deadline:
                    raise RuntimeError('lease not revoked after close')
                time.sleep(.02)
            state = exchange('check')
            if not state.startswith('clean:'):
                raise RuntimeError('tab state retained')
            if (i + 1) % 10 == 0:
                print('cycles', i + 1, state, flush=True)
        deadline = time.monotonic() + 4
        while state != 'clean:0' and time.monotonic() < deadline:
            time.sleep(.1)
            state = exchange('check')
        if state != 'clean:0' or counts.get('result') != 3 * cycles or counts.get('takeover') != cycles:
            raise RuntimeError('unexpected retained views or receipt counts')
        print('cycle total', cycles, state, counts, flush=True)

    with http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        launched = time.monotonic()
        options = ['--idle'] if idle else ['--load'] if load else ['--isolation'] if isolation else []
        child = subprocess.Popen([str(binary), *options], cwd=tmp, env={'HOME': str(tmp), 'TMPDIR': str(tmp),
            'PATH': '/usr/bin:/bin', 'CFFIXED_USER_HOME': str(tmp),
            'CAROLINE_APP_CONTROL_WAKE': '1' if wake else '0',
            'CAROLINE_FILTER_SUMMARY': '1' if filters else '0'}, text=True,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        try:
            exchange('\n'.join([str(server.server_port), api.HOST_TOKEN, *leases.values()]), 'ready')
            ready_ms = round((time.monotonic() - launched) * 1000)
            if isolation:
                from app_control_isolation_probe import run_isolation
                return run_isolation(rt, exchange, rounds, server.server_port, counts, wake, summary)
            if cycles:
                return cycle_tabs()
            if idle:
                from app_control_resource_probe import monitor
                time.sleep(6)  # let both timers start and let the first handshake finish
                monitor(child, idle, counts, wake)
                return
            first = measure('a')
            observed_ms = round((time.monotonic() - launched) * 1000)
            if cold:
                if counts.get('result') != 1 or (wake and not counts.get('wake')):
                    raise RuntimeError('first receipt or negotiated mode missing')
                sample = {'spawn_to_ready_ms': ready_ms, 'spawn_to_observed_ms': observed_ms,
                          'queued_ms': first['a']['queued_ms'], 'total_ms': first['a']['total_ms']}
                print(label, 'cold', json.dumps(sample), flush=True)
                return sample
            print(label, 'first', first, 'spawn_to_ready_ms', ready_ms, 'spawn_to_observed_ms', observed_ms, flush=True)
            if takeover:
                return check_takeover()
            if filters:
                from app_control_filter_probe import run_filters
                run_filters(rt, leases['a'], exchange, rounds, summary, negative_rounds)
                return
            if fault in ('lost-result', 'lost-ack'):
                check_lost_receipt()
                return
            if load:
                from app_control_resource_probe import monitor
                leases['d'] = claim('desk-window:fixture:navigation')
                exchange(leases['d'], 'desk')
                def ticks():
                    return [int(exchange('ticks-' + k)) for k in 'ab']
                baseline = ticks()
                start = time.monotonic()
                def workload(i):
                    measure('abd' if i % 2 == 0 else 'dba')
                    time.sleep(max(0, start + 2 * (i + 1) - time.monotonic()))
                monitor(child, load, counts, wake, workload)
                updates = [end - initial for end, initial in zip(ticks(), baseline)]
                print(label, 'DOM updates', updates, flush=True)
                if min(updates) < load * 8:
                    raise RuntimeError('DOM mutation rate below 8 Hz')
                return
            for group, keys in [('single', 'a'), ('dual', 'ab'), ('mixed', 'abd')]:
                if 'd' in keys:
                    leases['d'] = claim('desk-window:fixture:navigation')
                    exchange(leases['d'], 'desk')
                rows = [measure(keys if i % 2 == 0 else keys[::-1]) for i in range(rounds)]
                report = {'browser': summary([r[k] for r in rows for k in keys if k != 'd'])}
                if 'd' in keys:
                    report['desk'] = summary([r['d'] for r in rows])
                print(label, group, rounds, json.dumps(report), flush=True)
            if counts.get('result') != 1 + rounds * 6:
                raise RuntimeError('unexpected number of receipts')
            if fault and counts.get('wake', 0) != int(fault == 'unavailable'):
                raise RuntimeError('scheduler did not stop after a failed handshake or wait')
            if wake and not fault and counts.get('wake', 0) < rounds * 6:
                raise RuntimeError('wake mode did not remain active')
            print(label, 'requests', counts, flush=True)
        finally:
            child.stdin.close()
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill(); child.wait()
            server.shutdown()
            rt.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rounds', type=int, default=30, choices=range(1, 101), metavar='1..100')
    parser.add_argument('--wake', action='store_true', help='enable the experimental wake handshake in this child only')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--fault', choices=['legacy', 'unavailable', 'lost-result', 'lost-ack'],
                      help='inject a host fault against the local fixture only; implies --wake')
    mode.add_argument('--cold-pairs', type=int, choices=range(1, 101), metavar='1..100',
                      help='alternate fresh shell processes with new Runtime databases (not full app launches)')
    mode.add_argument('--cycles', type=int, default=0, help='open, inspect and close 1..100 local anonymous tabs; implies --wake')
    parser.add_argument('--slow-close', action='store_true', help='delay close receipt persistence by 350 ms in --cycles')
    mode.add_argument('--isolation', action='store_true', help='three local anonymous sessions plus foreground input probe (requires Pillow)')
    mode.add_argument('--takeover', action='store_true', help='pause a local tab between claim and native input')
    parser.add_argument('--resume-early', action='store_true', help='resume before delivering a stale claim response')
    mode.add_argument('--filters', action='store_true', help='compare separate and combined filter reads')
    parser.add_argument('--negative-rounds', type=int, default=1, choices=range(1, 101), metavar='1..100',
                        help='repeat stale result and same-URL replacement checks in filter mode')
    mode.add_argument('--idle', type=int, default=0, help='sample idle processes without leases')
    mode.add_argument('--load', type=int, default=0, help='mutate both pages at 10 Hz; submit a batch every 2 seconds')
    parser.add_argument('--cancel-close', action='store_true', help='inject lease cancellation before storing a close')
    args = parser.parse_args()
    if args.resume_early and not args.takeover:
        parser.error('--resume-early requires --takeover')
    if args.cancel_close and args.cycles != 1:
        parser.error('--cancel-close requires --cycles 1')
    if any(v and not 6 <= v <= 1800 for v in (args.idle, args.load)):
        parser.error('resource samples require 6..1800 seconds')
    if not 0 <= args.cycles <= 100 or args.slow_close and not args.cycles:
        parser.error('use --cycles 1..100 with optional --slow-close')
    if args.cold_pairs and args.wake:
        parser.error('cold pairs already include both schedulers')
    if sys.platform != 'darwin':
        parser.error('requires macOS and Swift')
    with tempfile.TemporaryDirectory(prefix='control-bench-') as scratch:
        tmp = Path(scratch)
        os.environ.pop('CAROLINE_APP_CONTROL_HOST_TOKEN', None)
        os.environ['HOME'] = scratch
        sys.path.insert(0, str(ROOT / 'caroline/lib'))
        sys.argv = ['test', str(ROOT / 'frontend'), '0', '0', scratch]
        binary = build(tmp, cycles=bool(args.cycles or args.isolation))
        if args.cold_pairs:
            rows = {False: [], True: []}
            for i in range(args.cold_pairs):
                for wake in ((False, True) if i % 2 == 0 else (True, False)):
                    with tempfile.TemporaryDirectory(dir=tmp) as trial:
                        rows[wake].append(run(Path(trial), binary, 0, wake, None, cold=True))
            for wake, samples in rows.items():
                print('wake' if wake else 'timer', 'pairs', len(samples), json.dumps(summary(samples)))
        else:
            run(tmp, binary, args.rounds, args.wake or bool(args.fault or args.cycles), args.fault,
                args.idle, args.load, cycles=args.cycles, slow_close=args.slow_close,
                cancel_close=args.cancel_close, filters=args.filters, negative_rounds=args.negative_rounds,
                takeover=args.takeover, resume_early=args.resume_early, isolation=args.isolation)

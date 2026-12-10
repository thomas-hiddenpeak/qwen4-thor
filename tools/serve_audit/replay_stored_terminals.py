"""Check six official SDKs against the native Responses read handler using retained Thor events."""
import argparse
from contextlib import contextmanager
import gzip
import hashlib
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time
from urllib.parse import parse_qs, urlsplit

from tools.serve_audit.response_event_matrix import changed_field, frames

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
SDKS = {'python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1',
        'node-6.34.0', 'node-7.47.0'}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def sources():
    directory = ROOT / 'docs/evidence'
    background = directory / 'serve-responses-background-business-20261109'
    cancelled = (background / 'background-remainder-01/cancelled-replay.wire').read_bytes()
    poll = (background / 'background-business-01/running-cancelled.poll.json').read_bytes()
    stored, = json.loads(poll)
    cancelled_events = frames(cancelled)
    assert stored['status'] == 'cancelled' and stored['id'] == cancelled_events[0]['response']['id']
    assert [e['sequence_number'] for e in cancelled_events] == list(range(22))
    assert cancelled_events[-1]['type'] == 'response.output_text.delta'

    previous = directory / 'serve-responses-stream-recovery-20261210'
    compressed = (previous / 'packaged-exchanges.json.gz').read_bytes()
    prior = json.loads((previous / 'packaged.json').read_bytes())
    assert digest(compressed) == prior['wire_sha256']
    wire = json.loads(gzip.decompress(compressed))['primary']
    complete = json.loads(wire['http-2.body'])
    events = frames((wire['prefix.sse'] + wire['http-1.body']).encode())
    last = prior['roles']['primary']['final_sequence']
    assert [e['sequence_number'] for e in events] == list(range(last + 1))
    assert events[-1]['response'] == complete and complete['status'] == 'completed'
    records = [(stored, cancelled_events), (complete, events)]
    cases = {'cancelled': (stored, None, 21), 'complete_empty': (complete, last, last),
             'complete_stream': (complete, 2, last), 'lookup_404': (complete, last, last)}
    pins = {'cancelled_sse': digest(cancelled), 'cancelled_poll': digest(poll),
            'completed_exchange_archive': digest(compressed)}
    return records, cases, pins


def pack(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode()


@contextmanager
def native(fixture, records, temporary):
    """Only outer storage metadata is synthetic. The public resources and events are retained data."""
    with tempfile.TemporaryDirectory(dir=temporary) as folder:
        directory = Path(folder)
        objects = directory / 'objects'
        objects.mkdir(mode=0o700)
        marker = objects / '.q4t-format'
        marker.write_bytes(b'q4t-native-object-store-v1\n')
        marker.chmod(0o600)
        owner = digest(b'client:cpu-a')
        for resource, events in records:
            identifier = resource['id']
            record = dict(format=1, owner=owner, kind='response', id=identifier, revision=1,
                          created_at=resource['created_at'], expires_at=int(time.time()) + 3600,
                          data=dict(response=resource, events=events, history=[], request={'stream': True}))
            path = objects / f'{owner}.response.{identifier}.json'
            path.write_bytes(pack(dict(record=record, sha256=digest(pack(record)))))
            path.chmod(0o600)
        with subprocess.Popen([fixture, '--responses-api-fixture', directory]) as proc:
            try:
                ready = directory / 'ready.json'
                until = time.monotonic() + 10
                while proc.poll() is None and time.monotonic() < until:
                    try:
                        address = json.loads(ready.read_bytes())
                        break
                    except (FileNotFoundError, json.JSONDecodeError):
                        time.sleep(.02)
                else:
                    raise RuntimeError('Native Responses fixture did not publish its listening port')
                assert address['pid'] == proc.pid
                yield address['port']
                connection = HTTPConnection('127.0.0.1', address['port'], timeout=5)
                try:
                    connection.request('POST', '/__fixture/stop', headers={'Authorization': 'Bearer cpu-a'})
                    reply = connection.getresponse()
                    assert reply.status == 200
                    reply.read()
                finally:
                    connection.close()
                assert proc.wait(timeout=6) == 0
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    proc.wait(timeout=6)


def recorder(port, cases, calls, views):
    class Recorder(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            name = self.headers['X-Test-Case']
            mode = self.headers['X-Test-Mode']
            resource, after, _ = cases[name]
            url = urlsplit(self.path)
            query = parse_qs(url.query)
            expected = {'stream': ['true'], 'include_obfuscation': ['false']}
            if after is not None:
                expected['starting_after'] = [str(after)]
            assert url.path == '/v1/responses/' + resource['id'] and query in ({}, expected)
            stream = bool(query)
            # Exercise real owner isolation when a caller can no longer read the stored object.
            owner = 'cpu-b' if name == 'lookup_404' and not stream else 'cpu-a'
            headers = {k: self.headers[k] for k in ('X-Stainless-Lang', 'X-Stainless-Package-Version', 'Accept')}
            headers['Authorization'] = 'Bearer ' + owner
            upstream = HTTPConnection('127.0.0.1', port, timeout=8)
            try:
                upstream.request('GET', self.path, headers=headers)
                reply = upstream.getresponse()
                body = reply.read()
                mime = reply.getheader('Content-Type')
                status = reply.status
            finally:
                upstream.close()
            calls.append(dict(mode=mode, case=name, stream=stream, status=status, body_sha256=digest(body)))
            if status == 200 and not stream:
                views[mode, name] = json.loads(body)
            elif status == 200 and stream:
                events = frames(body) if body else []
                last = cases[name][2]
                assert [e['sequence_number'] for e in events] == list(range(0 if after is None else after + 1, last + 1))
                if name == 'complete_stream':
                    assert events[-1]['type'] == 'response.completed'
                    views[mode, name] = events[-1]['response']
                elif name == 'cancelled':
                    assert events[-1]['type'] == 'response.output_text.delta'
                else:
                    assert body == b''
            self.send_response(status)
            self.send_header('Content-Type', mime)
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
    return Recorder


def exercise(plan, client_root, fixture, temporary):
    if not __debug__:
        raise RuntimeError('Run the stored-terminal audit with Python assertions enabled')
    if set(plan['sdks']) != SDKS:
        raise ValueError('Stored-terminal audit requires all six pinned SDK versions')
    records, cases, pins = sources()
    case_plan = {name: dict(id=row['id'], after=after) for name, (row, after, _) in cases.items()}
    rows, readers = {}, {}
    total = 0
    for sdk, location in plan['sdks'].items():
        calls, views = [], {}
        python = sdk.startswith('python-')
        reader = client_root / 'tools/serve_responses' / ('stream_client.py' if python else 'stream_client.mjs')
        readers[reader.name] = digest(reader.read_bytes())
        with native(fixture, records, temporary) as port, ThreadingHTTPServer(
                ('127.0.0.1', 0), recorder(port, cases, calls, views)) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            actor = dict(base=f'http://127.0.0.1:{server.server_port}/v1', reader=str(reader.resolve()),
                         sdk=location, cases=case_plan)
            command = ([location, '-IB', HERE / 'stored_terminal_sdk.py'] if python else
                       [plan['node'], HERE / 'stored_terminal_sdk.mjs'])
            try:
                wire = subprocess.check_output(command, input=json.dumps(actor), text=True, timeout=80,
                                               env={**os.environ, 'NO_PROXY': '127.0.0.1', 'CUDA_VISIBLE_DEVICES': ''})
            finally:
                server.shutdown()
                thread.join()
        result = json.loads(wire)
        assert result['version'] == sdk.split('-', 1)[1]
        modes = {'sync', 'async', 'sync_strict', 'async_strict'} if python else {'async'}
        assert result['modes'].keys() == modes
        rows[sdk] = {}
        for mode, outcomes in result['modes'].items():
            assert outcomes.keys() == cases.keys()
            rows[sdk][mode] = {}
            for name, answer in outcomes.items():
                original, _, last = cases[name]
                identifier = original['id']
                observed = [r for r in calls if r['mode'] == mode and r['case'] == name]
                statuses = [200] if name == 'complete_stream' else [200, 404 if name == 'lookup_404' else 200]
                assert [r['status'] for r in observed] == statuses
                assert [r['stream'] for r in observed] == [True, False][:len(statuses)]
                assert answer['id'] == identifier and answer['sequence'] == last
                assert answer['lookup_ids'] == ([] if len(statuses) == 1 else [identifier])
                if name == 'lookup_404':
                    assert answer['resource'] is None and answer['error'] == 'NotFoundError'
                else:
                    view = views[mode, name]
                    expected = dict(original)
                    if sdk in {'python-2.8.1', 'node-6.34.0'} and expected.get('prompt_cache_retention') == 'in_memory':
                        expected['prompt_cache_retention'] = 'in-memory'
                    assert changed_field(expected, view) is None, (sdk, mode, name, changed_field(expected, view))
                    difference = changed_field(view, answer['resource'])
                    assert difference is None and answer['error'] is None, (sdk, mode, name, difference)
                rows[sdk][mode][name] = dict(response_id=identifier, last_sequence=last,
                    status=original['status'] if name != 'lookup_404' else None,
                    lookup_ids=answer['lookup_ids'], sdk_error=answer['error'], exchanges=observed)
        assert len(calls) == 7 * len(modes)
        total += len(calls)
    return dict(model_starts=0, requests=total, modes=sum(map(len, rows.values())), source_sha256=pins,
                native_fixture_sha256=digest(fixture.read_bytes()), readers=readers, sdks=rows,
                transport='Native Responses HTTP reads of two retained Thor journals in private CPU fixture storage. '
                          'An ordinary GET under another fixture owner supplies the 404 control.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sdk-plan', type=Path, required=True)
    parser.add_argument('--client-root', type=Path, default=ROOT)
    parser.add_argument('--native-fixture', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    record = exercise(json.loads(args.sdk_plan.read_bytes()), args.client_root, args.native_fixture, args.output.parent)
    with args.output.open('x') as stream:
        json.dump(record, stream, indent=2, ensure_ascii=False)
        stream.write('\n')
    print(f"{record['requests']} native GETs in {record['modes']} modes across {len(record['sdks'])} SDK versions")

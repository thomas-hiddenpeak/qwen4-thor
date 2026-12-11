"""Replay the captured ChatKit feedback, real tool result and object revisions."""
import base64
import gzip
import hashlib
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.evalscope.nvml_process_query import verify_lease_samples


def require(ok, label):
    if not ok:
        raise ValueError(label)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def events(raw):
    frames = re.split(rb'\r?\n\r?\n', raw)
    require(frames.pop() == b'', 'incomplete event stream')
    result = []
    for frame in frames:
        lines = [line[5:].lstrip() for line in frame.splitlines()
                 if line.startswith(b'data:')]
        if lines:
            result.append(json.loads(b'\n'.join(lines)))
    return result


def single(rows, label):
    require(len(rows) == 1, label)
    return rows[0]


def inspect_case(row, pub, version):
    sdk = row['sdk']
    exchanges = sdk['exchanges']
    statuses = {'agent': 201, 'session': 200, 'browser-call': 200,
                'browser-stream': 200, 'browser-history': 200, 'visible-vote': 200,
                'repeat-vote': 200, 'mixed-vote': 404, 'sdk-history': 200,
                'foreign-history': 404}
    require([(x['label'], x['status']) for x in exchanges] == list(statuses.items()),
            'actual HTTPS responses')
    trace = {x['trace'] for x in exchanges}
    require(len(trace) == 10 and all(re.fullmatch(r'req-[a-f0-9]{32}', x) for x in trace),
            'independent HTTP trace IDs')
    require(sdk['sdk'] == version and sdk['workflow_sdk'] == '7.47.0',
            'management client versions')
    require(sdk['status'] == 'PASS' and sdk['sourceHash'] == pub['receipt_sha256'] and
            int(sdk['revision']) == pub['revision'], 'source read')
    bodies = {}
    for exchange in exchanges:
        name = exchange['label']
        raw = base64.b64decode(row['bodies'][name], validate=True)
        require(digest(raw) == exchange['saved_sha256'], name + ' capture')
        require(b'cksec_' not in raw, name + ' contains a session secret')
        if name == 'session':
            require(not exchange['saved_original'] and
                    json.loads(raw)['credential_issued'] is True, 'redacted session')
        else:
            require(exchange['saved_original'] and digest(raw) == exchange['response_sha256'] and
                    len(raw) == exchange['response_bytes'], name + ' original wire')
        bodies[name] = events(raw) if name in ('browser-call', 'browser-stream') else json.loads(raw)
    require(set(bodies) == set(row['bodies']), 'unexpected response capture')
    thread = single([e['thread']['id'] for e in bodies['browser-call']
                     if e['type'] == 'thread.created'], 'one thread')
    call = single([e['item'] for e in bodies['browser-call'] if e['type'] == 'thread.item.done'
                   and e['item']['type'] == 'client_tool_call'], 'one tool call')
    require(thread == sdk['thread'] and call['name'] == 'read_release' and
            call['arguments'] == {} and call['status'] == 'pending' and
            call['id'] == sdk['call_item'] and call['call_id'] == sdk['call'], 'pending tool')
    stream = bodies['browser-stream']
    updated = single([e['item'] for e in stream if e['type'] == 'thread.item.replaced' and
                      e['item']['id'] == call['id']], 'one associated result')
    require(updated['call_id'] == call['call_id'] and updated['output'] == {'revision': pub['revision']}
            and sdk['tool_executions'] == 1, 'real tool result')
    message = single([e['item'] for e in stream if e['type'] == 'thread.item.done' and
                      e['item']['type'] == 'assistant_message'], 'one complete answer')
    item = message['id']
    part = single(message['content'], 'one answer part')
    require(item == sdk['item'] and part['text'] == sdk['answer'] and
            part['annotations'] == [], 'original answer')
    page = bodies['browser-history']
    require(not page['has_more'] and [m['type'] for m in page['data']] ==
            ['user_message', 'client_tool_call', 'assistant_message'] and page['data'][-1] == message,
            'browser item and ID')
    api_items = bodies['sdk-history']['data']
    require([m['id'] for m in api_items] == [m['id'] for m in page['data']] and
            api_items[-1]['content'] == message['content'], 'official client reads same items')
    try:
        answer = json.loads(part['text'])
        matches = (isinstance(answer, dict) and set(answer) == {'revision'} and
                   type(answer['revision']) is int and answer['revision'] == pub['revision'])
    except (ValueError, TypeError):
        matches = False
    kind = 'positive' if matches else 'negative'
    require(sdk['quality'] is matches and sdk['kind'] == kind, 'independent answer quality')
    require(bodies['visible-vote'] == bodies['repeat-vote'] == {} and
            bodies['mixed-vote']['error']['code'] == 'object_not_found', 'valid and rejected feedback')
    require('error' in bodies['foreign-history'], 'other client cannot read the thread')
    before, accepted = sdk['before'], sdk['accepted']
    require(before['votes'] == {} and accepted['revision'] == before['revision'] + 1 and
            before['sha256'] != accepted['sha256'] and accepted['votes'] == {item: kind} and
            sdk['repeated'] == sdk['rejected'] == accepted and
            row['final_thread_sha256'] == accepted['sha256'], 'durable, atomic feedback')
    return int(matches)


def main():
    report = json.loads((HERE / 'device.json').read_bytes())
    raw = (HERE / 'device.http.json.gz').read_bytes()
    require(digest(raw) == report['capture_sha256'], 'compressed capture')
    require(digest((HERE / 'cpu.json').read_bytes()) == report['cpu_sha256'], 'host regressions')
    data = json.loads(gzip.decompress(raw))
    registration = report['registered_predecessor']
    require(registration['revision'] == 758 and registration['desired'] == 'STOPPED',
            'registered source identity')
    programs = report['programs']
    require(set(programs) == set(data['runs']) == {'primary', 'fallback'}, 'two independent programs')
    require(all(programs['primary'][key] != programs['fallback'][key]
                for key in ('source', 'binary', 'protocol', 'parent_manifest')), 'distinct lineages')
    require(programs['primary']['ingress'] == programs['fallback']['ingress'], 'registered gateway')
    pids = set()
    qualities = {}
    for role, cases in data['runs'].items():
        native = programs[role]
        require(native['parent_manifest'] == registration[role] and
                set(cases) == {'primary', 'light'}, role + ' provenance')
        qualities[role] = {}
        for profile, row in cases.items():
            run = row['execution']
            require(run['role'] == role and run['profile'] == profile and run['status'] == 'PASS'
                    and run['engine'] == native['binary'] and run['ingress'] == native['ingress']
                    and run['protocol'] == native['protocol'], 'executed profile')
            require((run['starts'], run['model_exit'], run['generations'], run['http_calls']) ==
                    (1, 0, 2, 11) and run['ports_free'] and run['registered_unchanged'], 'clean shutdown')
            require(run['pid'] not in pids, 'unique model')
            pids.add(run['pid'])
            sdk_version = '6.34.0' if role == 'primary' else '7.47.0'
            qualities[role][profile] = bool(inspect_case(row, registration, sdk_version))
    require(qualities == report['answer_matched'] and len(pids) == 4, 'quality by profile')
    monitor = data['monitor']
    samples = monitor['samples']
    lease = monitor['exit']
    verify_lease_samples(lease, samples)
    require(lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0 and
            lease['lease_inherited_by_child'] and lease['nvml_session']['worker_reaped'] and
            not samples[-1]['pids'] and {pid for s in samples for pid in s['pids']} == pids and
            len(samples) == report['strict_samples'], 'GPU ownership and release')
    require((report['model_starts'], report['model_turns'], report['https_requests'],
             report['tool_executions']) == (4, 8, 44, 4), 'bounded business')
    print('Replayed four ChatKit feedback workflows, exact persisted revisions and GPU cleanup.')


if __name__ == '__main__':
    main()

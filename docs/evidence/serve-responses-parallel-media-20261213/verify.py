"""Verify the recorded public exchanges, original pixels and native cleanup offline."""
import base64
import gzip
import hashlib
import json
from pathlib import Path
import re
import struct
import tarfile
import zlib

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
summary = json.loads((HERE / 'summary.json').read_bytes())
archive = HERE / 'runs.tar.gz'
assert hashlib.sha256(archive.read_bytes()).hexdigest() == summary['archive_sha256']
with tarfile.open(archive, 'r:gz') as tar:
    files = {item.name: tar.extractfile(item).read() for item in tar if item.isfile()}
    assert len(files) == len(tar.getmembers())

def read(name):
    return json.loads(files[name])

def wire(attempt, label):
    return gzip.decompress(files[f'run-{attempt:02d}/{label}.wire.gz'])

def request(attempt, label):
    return read(f'run-{attempt:02d}/{label}.request.json')

def stream(attempt, label):
    events = []
    for block in wire(attempt, label).decode().replace('\r\n', '\n').split('\n\n'):
        lines = [line for line in block.splitlines() if line and not line.startswith(':')]
        if not lines:
            continue
        event_name, payload = lines
        assert payload.startswith('data: ')
        event = json.loads(payload[6:])
        assert event_name == 'event: ' + event['type'] and event['sequence_number'] == len(events)
        events.append(event)
    assert events[0]['type'] == 'response.created'
    assert events[-1]['type'] == 'response.completed'
    assert sum(e['type'] == 'response.completed' for e in events) == 1
    return events

def answer(response):
    assert response['status'] == 'completed' and not response['error']
    msg, = response['output']
    assert msg['type'] == 'message' and msg['role'] == 'assistant'
    part, = msg['content']
    assert part['type'] == 'output_text'
    return json.loads(part['text'])

def panel(attempt, slot, rgb):
    """The stored Pillow reference is a 192×192 uniform RGB patch."""
    raw = files[f'run-{attempt:02d}/{slot}.png']
    assert raw.startswith(b'\x89PNG\r\n\x1a\n')
    offset = 8
    compressed = bytearray()
    while offset < len(raw):
        length, = struct.unpack_from('>I', raw, offset)
        tag = raw[offset+4:offset+8]
        chunk = raw[offset+8:offset+8+length]
        if tag == b'IHDR':
            assert struct.unpack('>IIBBBBB', chunk) == (192, 192, 8, 2, 0, 0, 0)
        elif tag == b'IDAT':
            compressed.extend(chunk)
        offset += 12 + length
    # Sub filter on the first row, Up on each subsequent identical row.
    assert zlib.decompress(compressed) == (b'\1' + bytes(rgb) + bytes(573) +
                                           (b'\2' + bytes(576)) * 191)
    return raw

image = REPO / summary['original_image']
assert hashlib.sha256(image.read_bytes()).hexdigest() == summary['original_image_sha256']
original = {'alpha':'red', 'beta':'green'}
swapped = {'alpha':'green', 'beta':'red'}
pixels = {name:panel(2, name, rgb) for name, rgb in [('alpha',(255,0,0)),('beta',(0,255,0))]}
for tag in (3, 4, 5):
    assert all(files[f'run-{tag:02d}/{slot}.png'] == data for slot, data in pixels.items())

cases = files['checks/final-cases.txt'].decode().splitlines()
result = files['checks/final.txt'].decode()
assert len(cases) == len(set(cases)) == summary['cpu_cases'] == 13
assert {v for v in re.findall(r'^\[PASS\] (\S+)$', result, re.M)} == set(cases)
assert '13 tests, 13 passed, 0 failed, 0 skipped' in result
assert b'media tool results must follow call order' in files['checks/regression-before.txt']
assert b'[FAIL] responses_completed_assistant_text_keeps_pending_parallel_batch' in files['checks/history-red.txt']
assert b"KeyError: 'media_enabled'" in files['checks/startup-assertion.txt']
inventory = read('checks/inventory-final.log')
assert inventory['inventory_current'] and not inventory['errors'] and inventory['mutation_checks'] == 41

issued = json.loads((HERE.parent / 'serve-assistants-terminal-release-20261213' / 'issued.json').read_bytes())['publication']
assert issued['publication_revision'] == summary['registered_revision'] == 774
assert issued['desired'] == summary['registered_state'] == 'STOPPED'
expected_paths = read('run-01/result.json')['protected']
assert len(expected_paths) == issued['protected_files'] == summary['registered_inputs']
for i, (requests, accepted) in enumerate([(0,False),(11,True),(3,False),(6,True),(2,True)], 1):
    row = summary['attempts'][i-1]
    prefix = f'run-{i:02d}/'
    result = read(prefix+'result.json')
    assert result['registered_revision'] == 774 and result['manifest'] == issued['primary']
    assert result['registered_engine'] == issued['engine'] and result['protected'] == expected_paths
    assert result['starts'] == row['model_starts'] == 1 and result['model_exit'] == 0
    assert result['protected_unchanged'] and result['ports_free']
    assert (result['status'] == 'PASS') == accepted
    if requests:
        exchanges = read(prefix+'http.json')
        assert len(exchanges) == row['requests'] == requests
        assert len({x['label'] for x in exchanges}) == requests
        assert all(wire(i,x['label']) for x in exchanges)
    if i >= 4:
        assert result['original_store_unchanged'] and result['copied_objects_files'] == 10
    lease = read(f'lease-{i:02d}/exit.json')
    assert lease['compute_backend'] == 'nvml' and lease['lease_inherited_by_child']
    assert lease['nvml_session']['worker_reaped'] and lease['nvml_session']['status'] == 'OK'
    assert lease['status'] == row['outcome'] == ('COMPLETED' if accepted else 'COMMAND_FAILED')
    events = [json.loads(line) for line in files[f'lease-{i:02d}/events.jsonl'].splitlines()]
    assert (events[0]['event'], events[-1]['event']) == ('lease_acquired','lease_released')
    assert row['lease_seconds'] == round(events[-1]['monotonic']-events[0]['monotonic'],3)
assert files['lease-05/exit.json'] == (HERE/'lease.json').read_bytes()
assert summary['model_starts'] == 5 and sum(v['requests'] for v in summary['attempts']) == summary['client_requests'] == 22
assert summary['lease_seconds'] == round(sum(v['lease_seconds'] for v in summary['attempts']),3)
assert summary['final'] == read('checks/program-guard.json')
assert summary['final']['engine'] == read('run-05/result.json')['engine']
assert summary['final']['protocol'] == read('run-05/result.json')['protocol']

named = json.loads(wire(2,'dispatch'))
assert named['tool_choice']['type'] == 'function' and len(named['output']) == 1
assert named['output'][0]['type'] == 'function_call'
ordered = json.loads(wire(2,'ordered'))
reverse = stream(2,'reversed')
assert answer(ordered) == answer(reverse[-1]['response']) == original
assert answer(json.loads(wire(2,'swapped'))) == swapped
for label, response in [('ordered',ordered),('reversed',reverse[-1]['response'])]:
    assert response['usage']['input_tokens'] == json.loads(wire(2,'count-'+label))['input_tokens'] == 562
refs = [[x['call_id'],x['output'][0]['file_id']] for x in json.loads(wire(2,'stored-inputs'))['data']
        if x['type'] == 'function_call_output']
assert refs == [[x['call_id'],x['output'][0]['file_id']] for x in request(2,'reversed')['input'] if x.get('type')=='function_call_output']
rows = {v['label']:v['status'] for v in read('run-02/http.json')}
assert rows['other-tenant'] == 404 and rows['duplicate'] == 400
matrix = json.loads((HERE/'clients.json').read_bytes())
assert sorted(matrix) == sorted(['python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0'])
for name, reader in matrix.items():
    assert reader['version'] == name.split('-',1)[1] and reader['refs'] == refs
    assert reader['requests'] == 2 and reader['frames'] == len(reverse) == 20 and reader['answer'] == original

dispatch = json.loads(wire(3,'required-explicit'))
assert request(3,'required-explicit')['tool_choice'] == 'required'
assert len(json.loads(wire(3,'required'))['output']) == 1
left, gap, right = dispatch['output']
assert [left['type'],gap['type'],right['type']] == ['function_call','message','function_call']
assert left['name'] == right['name'] == 'read_panel' and gap['content'][0]['text'] == '\n'
calls = [(item['call_id'],json.loads(item['arguments'])['slot']) for item in (left,right)]
assert [slot for _,slot in calls] == ['alpha','beta'] and calls[0][0] != calls[1][0]
original_input = request(3,'pair-reversed')
assert original_input['previous_response_id'] == dispatch['id'] == summary['recovered_response']
assert json.loads(wire(3,'pair-reversed'))['error']['message'] == 'missing output for a tool call'
for item,(call_id,slot) in zip(original_input['input'],reversed(calls),strict=True):
    assert item['call_id'] == call_id and item['type'] == 'function_call_output'
    assert base64.b64decode(item['output'][0]['image_url'].split(',',1)[1],validate=True) == pixels[slot]
assert json.loads(wire(4,'resume-parent'))['output'] == dispatch['output']
for attempt,label in ((4,'resume-exact'),(5,'final-resume')):
    assert request(attempt,label) == original_input
    frames = stream(attempt,label)
    result = frames[-1]['response']
    assert answer(result) == original and result['previous_response_id'] == dispatch['id']
    assert result['usage']['input_tokens'] == summary['input_tokens'] == 596
    assert len(frames) == summary['frames'] == 20
assert json.loads(wire(4,'resume-count'))['input_tokens'] == 596
assert answer(json.loads(wire(4,'resume-swap'))) == swapped
assert json.loads(wire(4,'resume-duplicate'))['error']['param'].endswith('.call_id')
recovered = json.loads(wire(4,'resume-inputs'))['data']
assert next(x for x in recovered if x.get('id') == gap['id']) == gap
assert [x['call_id'] for x in recovered if x.get('type')=='function_call_output'] == [c for c,_ in reversed(calls)]
assert json.loads(wire(5,'partial-boundary'))['error']['message'] == 'missing output for a tool call'
assert [r['status'] for r in read('run-05/http.json')] == [400, 200]
print(f"{len(cases)} CPU contracts, six SDK readers, historical Responses recovery, 22 HTTPS requests and five released leases verified")

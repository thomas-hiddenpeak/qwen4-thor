"""Capture CPU resolution and both public views of a stored function result."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
IMAGE = dict(type='input_image', image_url='https://example.invalid/image')
FILE = dict(type='input_file', file_data='data:text/plain;base64,YQ==', filename='a.txt',
            file_url=None, prompt_cache_breakpoint=None)


def result(part, kind='function_call_output'):
    if kind == 'message':
        return dict(type=kind, role='user', content=[part])
    return dict(type=kind, call_id='c', output=[part])


def vectors():
    for label, part in [('image', IMAGE), ('cache', dict(IMAGE, detail='low', prompt_cache_breakpoint=None)),
                        ('filename', dict(FILE, filename=None)),
                        ('data', dict(type='input_file', file_data=None, file_id='file_ref')),
                        ('location', dict(FILE, file_data=None, file_url='https://example.invalid/file'))]:
        yield label, result(part), 200
        for kind in ('message', 'custom_tool_call_output'):
            yield label+'-'+kind, result(part, kind), 400
    for label, part in [('explicit-detail', dict(IMAGE, detail=None)),
                        ('conflict', dict(FILE, file_id='file_b')),
                        ('empty', dict(FILE, file_data=None)),
                        ('cache-false', dict(FILE, prompt_cache_breakpoint=False))]:
        yield label, result(part), 400


def capture(binary, folder):
    steps = {}
    with tempfile.TemporaryDirectory(dir=folder) as tmp, subprocess.Popen(
            [binary, Path(tmp)/'objects'], text=True, stdin=-1, stdout=-1) as child:
        def run(key, **task):
            print(json.dumps(task), file=child.stdin, flush=True)
            reply = json.loads(child.stdout.readline())
            steps[key] = dict(task=task, reply=reply)
            return reply['value']
        for label, item, _ in vectors():
            run(label, op='resolve', body=[item])
        conv = run('create', op='POST', path='/v1/conversations', body={})
        call = dict(type='function_call', call_id='c', name='read', arguments='{}')
        run('inputs', op='page', body=dict(model='cpu', conversation=conv['id'], input=[call, result(FILE)]))
        run('conversation', op='GET', path='/v1/conversations/'+conv['id']+'/items?order=asc')
        child.stdin.close()
        assert child.wait(timeout=10) == 0
    return steps


def verify(data):
    link = json.loads((HERE/'native-link.json').read_bytes())
    anchor = json.loads((HERE.parent/'serve-mcp-mixed-resume-20261221/after-link.json').read_bytes())
    assert all(link[k] == anchor[k] for k in ('manifest','engine','linked'))
    assert link['inputs'] == {'probe.cpp': sha256((HERE/'probe.cpp').read_bytes()).hexdigest()}
    rows = list(vectors())
    assert len(data) == len(rows)+3 == 22
    for label, item, code in rows:
        step = data[label]
        assert step['task'] == dict(op='resolve', body=[item])
        assert step['reply']['status'] == code, label
        if code == 200:
            assert step['reply']['value']['data'][0]['output'] == item['output']
    for key in ('create', 'inputs', 'conversation'):
        assert data[key]['reply']['status'] == 200
    conv = data['create']['reply']['value']['id']
    assert data['inputs']['task']['body']['conversation'] == conv
    assert data['conversation']['task']['path'] == '/v1/conversations/'+conv+'/items?order=asc'
    inputs = data['inputs']['reply']['value']['data']
    stored = data['conversation']['reply']['value']['data']
    assert len(inputs) == 2 and inputs == stored[:2] and len(stored) == 3
    assert inputs[1]['type'] == 'function_call_output' and inputs[1]['output'] == [FILE]
    print(len(rows), 'native inputs, stored response and bound conversation verified')


if __name__ == '__main__':
    log = capture(Path(sys.argv[1]).resolve(), Path(sys.argv[2]))
    with Path(sys.argv[3]).open('x') as stream:
        json.dump(log, stream, indent=2)
        stream.write('\n')
    verify(log)

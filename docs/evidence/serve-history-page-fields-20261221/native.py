"""Read stored messages through the existing in-process CPU probe."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
LINK = HERE.parent/'serve-history-media-pages-20261221/native-link.json'


def exercise(send):
    for role in ('user', 'system', 'developer', 'assistant'):
        for phase in (None, 'commentary', 'final_answer'):
            name = role+'-'+str(phase)
            msg = dict(role=role, content='check', phase=phase)
            reply = send(name, dict(op='page', body=dict(model='cpu', input=[msg])))
            if phase is not None and role != 'assistant':
                assert reply['status'] == 400, reply
                continue
            assert reply['status'] == 200, (name, reply)
            page = reply['value']
            item, = page['data']
            assert item['role'] == role and item['status'] == 'completed' and item['type'] == 'message'
            assert item['content'] == [dict(type='input_text', text='check')]
            assert item['phase'] == phase
    call = dict(type='custom_tool_call', call_id='custom', name='read', input='x')
    result = dict(type='custom_tool_call_output', call_id='custom', output='ok')
    reply = send('custom-inputs', dict(op='page', body=dict(model='cpu', input=[call, result])))
    assert reply['status'] == 200, reply
    assert [x['status'] for x in reply['value']['data']] == ['completed', 'completed']


if __name__ == '__main__':
    binary, work, output = map(Path, sys.argv[1:])
    assert sha256(binary.read_bytes()).hexdigest() == json.loads(LINK.read_bytes())['binary']
    records = {}
    with tempfile.TemporaryDirectory(dir=work) as root, subprocess.Popen(
            [binary, Path(root)/'store'], text=True, stdin=-1, stdout=-1) as child:
        def send(key, task):
            print(json.dumps(task), file=child.stdin, flush=True)
            reply = json.loads(child.stdout.readline())
            records[key] = dict(task=task, reply=reply)
            return reply
        exercise(send)
        child.stdin.close()
        assert child.wait(timeout=15) == 0
    with output.open('x') as stream:
        json.dump(records, stream, indent=2)
        stream.write('\n')

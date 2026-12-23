"""Read a program child directly from the smaller archive, without follow-up helpers."""
import json
from pathlib import Path
import subprocess
import sys


def direct(samples):
    result = []
    for name, row in samples.items():
        stage, mode, change = name.split('/')
        if mode != 'get' or change == 'page':
            continue
        src = row['source']
        if stage == 'later':
            records = src['history']['program_dispatches']
        else:
            record = dict(request=src['request'], response=src['resource'], response_id=src['resource']['id'])
            if src['version']:
                record['prompt_version'] = src['version']
            records = [record]
        history = dict(inherited=row['before'], program_dispatches=records)
        result.append([row['reply'], row['body'], history, change])
    assert len(result) == 12
    return json.dumps(result).encode()


def run(root, samples):
    payload = direct(samples)
    for command in ([sys.executable, '-IB', Path(__file__).resolve(), root],
                    ['node', Path(__file__).with_suffix('.mjs'), root]):
        subprocess.run(command, input=payload, cwd=root, check=True, timeout=30)


if __name__ == '__main__':
    sys.path.insert(0, sys.argv[1])
    from tools.serve_responses import stream_client as api
    for reply, request, history, change in json.load(sys.stdin):
        try:
            calls = api.response_client_calls(reply, request=request, response_id=reply['id'], tool_history=history)
            assert change == 'ok' and len(calls) == 1 and calls[0]['name'] == 'read_release'
        except api.ResponseStreamProtocolError as e:
            assert change != 'ok'
            assert str(e) == ('Function arguments differ from declaration' if change == 'arguments'
                              else 'Missing original program declaration')
    print('Python verified 12 direct reads')

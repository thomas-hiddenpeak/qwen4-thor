"""Exercise hosted execution receipts using captured data only. No worker runs."""
from copy import deepcopy
import gzip
import json
from pathlib import Path
import tarfile

ROOT = Path(__file__).resolve().parent.parent
INTERPRETER = ROOT / 'serve-responses-interpreter-visibility-20261209/responses.tar.gz'
SHELL = ROOT / 'serve-hosted-shell-output-20261212/wire.json.gz'
ERRORS = ROOT / 'serve-direct-python-terminal-20261212/wire.json.gz'
LOGS = ['code_interpreter_call.outputs']


def cases():
    rows = {}

    def add(name, request, response, events=None, *, get=None, fallback=False, valid=True, resume=False):
        assert name not in rows
        rows[name] = deepcopy(dict(request=request, response=response, events=events, get=get,
                                   fallback=fallback, resume=resume, valid=valid))

    def stream(wire):
        return [json.loads(line[5:]) for line in wire.splitlines() if line.startswith('data: {')]

    with tarfile.open(INTERPRETER) as t:
        for role in ('fallback', 'primary'):
            for visibility in ('default', 'included'):
                key = role + '/' + visibility + '-'

                def load(name):
                    return t.extractfile(key + name).read().decode()

                body = json.loads(load('create.request.json'))
                raw = load('create.wire')
                output = stream(raw) if body['stream'] else None
                add(key + 'create', body, output[-1]['response'] if output else json.loads(raw), output)
                for which, keys in [('default', []), ('included', LOGS)]:
                    response = json.loads(load('get-' + which + '.wire'))
                    events = stream(load('replay-' + which + '.wire'))
                    assert events[-1]['response']['output'] == response['output']
                    add(key + 'get-' + which, body, response, get=keys)
                    add(key + 'replay-' + which, body, response, events, get=keys)
    assert events[8]['item'] == response['output'][0]
    add('interpreter-lost', body, response, events[:9], get=LOGS, fallback=True)
    add('interpreter-suffix', body, response, events[2:], get=LOGS, resume=True)
    add('interpreter-leak', body, response, get=[], valid=False)
    for label, logs in [('missing', None), ('empty', []), ('bad', [{'type': 'logs', 'logs': 5}]),
                        ('oversize', [{'type': 'logs', 'logs': '字' * 23211}])]:
        changed = deepcopy(response)
        changed['output'][0]['outputs'] = logs
        add('interpreter-' + label, body, changed, get=LOGS, valid=False)
    changed = deepcopy(events)
    changed[8]['item']['outputs'][0]['logs'] = 'another revision'
    add('interpreter-done', body, response, changed, get=LOGS, valid=False)
    add('interpreter-resume', body, response, changed[2:], get=LOGS, resume=True, valid=False)
    add('interpreter-lookup', body, response, changed[:9], get=LOGS, fallback=True, valid=False)
    changed = deepcopy(events)
    changed[2]['item']['outputs'] = [{'type': 'logs', 'logs': 'early'}]
    add('interpreter-early', body, response, changed, get=LOGS, valid=False)
    changed = deepcopy(response)
    changed['output'][0]['container_id'] = 'cntr_other'
    add('interpreter-owner', body, changed, get=LOGS, valid=False)

    # The remaining GETs use retained tool settings and a local input placeholder.
    def options(r):
        body = {k: r[k] for k in ['tools', 'model', 'max_tool_calls', 'tool_choice', 'parallel_tool_calls']}
        return dict(body, input='project record', stream=True)

    error = json.loads(json.loads(gzip.decompress(ERRORS.read_bytes()))['exception'])
    add('interpreter-failed', options(error), error, get=LOGS)
    add('interpreter-failed-leak', options(error), error, get=[], valid=False)
    wire = json.loads(gzip.decompress(SHELL.read_bytes()))
    stored, auto = (json.loads(wire[key]) for key in ['stored', 'auto'])
    events = stream(wire['replay'])
    assert events[-1]['response']['output'] == stored['output']
    q = options(stored)
    add('shell-auto', options(auto), auto, get=[])
    add('shell-stored', q, stored, get=[])
    add('shell-replay', q, stored, events, get=[])
    add('shell-rejoin', q, stored, events[2:], get=[], resume=True)
    add('shell-prefix', q, stored, events[:10], get=[], fallback=True)
    add('shell-lookup', q, stored, events[:13], get=[], fallback=True)
    for label in ('stdout', 'stderr', 'index', 'identity', 'command-end', 'outcome', 'item-end', 'limit'):
        changed = deepcopy(events)
        if label == 'stdout':
            changed[8]['delta']['stdout'] = 'OTHER'
        elif label == 'stderr':
            changed[10]['delta']['stderr'] = 'OTHER'
        elif label == 'index':
            changed[9]['command_index'] = 1
        elif label == 'identity':
            changed[9]['item_id'] = 'sho_other'
        elif label == 'command-end':
            changed[11]['output'][0]['stdout'] = 'changed'
        elif label == 'outcome':
            changed[11]['output'][0]['outcome']['exit_code'] = 0
        elif label == 'item-end':
            changed[12]['item']['output'][0]['stderr'] = ''
        else:
            changed[12]['item']['max_output_length'] = 32
        add('shell-' + label, q, stored, changed, get=[], valid=False)
        add('shell-resume-' + label, q, stored, changed[2:], get=[], resume=True, valid=False)
        add('shell-lookup-' + label, q, stored, changed[:13], get=[], fallback=True, valid=False)
    for label in ('count', 'timeout', 'code', 'owner', 'size', 'limit'):
        changed = deepcopy(stored)
        call, receipt = changed['output'][:2]
        if label == 'count':
            receipt['output'] *= 2
        elif label == 'timeout':
            receipt['output'][0]['outcome'] = {'type': 'timeout'}
        elif label == 'code':
            receipt['output'][0]['outcome']['exit_code'] = 256
        elif label == 'owner':
            call['environment']['container_id'] = 'cntr_other'
        elif label == 'limit':
            receipt['max_output_length'] = 100
        else:
            receipt['output'][0]['stdout'] = 'a' * 65537
        add('shell-invalid-' + label, q, changed, get=[], valid=False)
    return rows

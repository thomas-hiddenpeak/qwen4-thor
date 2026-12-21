"""Reuse the recorded project lookup and child answer with one explicit replay."""
from copy import deepcopy
import gzip
import json
from pathlib import Path


def wire(events):
    return ''.join('event: ' + e['type'] + '\r\ndata: ' + json.dumps(e) + '\r\n\r\n' for e in events)


def rows():
    root = Path('docs/evidence')
    project = root / 'serve-prompts-business-20261110'
    request = json.loads((project/'background-tool.request.json').read_bytes())['request']
    stream = [json.loads(line[5:]) for line in (project/'background-replay.wire').read_bytes().splitlines()
              if line.startswith(b'data:')]
    agent = json.loads(gzip.decompress((root/'serve-agent-probabilities-20261215/http.json.gz').read_bytes()))
    multi = json.loads(agent['ordinary-request.json'])
    delegated = [json.loads(line[6:]) for line in agent['ordinary-stream.wire'].splitlines()
                 if line.startswith('data: {')]
    assert len(stream) == 31 and len(delegated) == 24
    cases = {}

    def add(label, body, events, revised, valid, *, agents=False):
        resource = events[-1]['response']
        for beta in (False, True):
            for mode in ('suffix', 'lookup'):
                key = '/'.join(('beta' if beta else 'standard', mode, label))
                assert key not in cases
                after = 0 if mode == 'lookup' else len(events) - 2
                initial = events[1:2] if mode == 'lookup' else events[-1:]
                cases[key] = dict(rid=resource['id'], status=resource['status'], body=body, mode=mode,
                                  beta=beta, agents=agents, after=after, valid=valid,
                                  wire=wire(initial), full=wire(revised), saved=json.dumps(resource))

    # Both ends are individually valid. A different diagnosis can cause an
    # application to retry or to classify the same failure as a user error.
    failure = dict(code='server_error', type='model_execution_failed', message='Execution stopped')
    limit = dict(reason='max_output_tokens')
    for label, original, revised, valid in (
        ('failed', failure, failure, True),
        ('reordered', failure, dict(reversed(list(failure.items()))), True),
        ('code', failure, dict(failure, code='invalid_prompt'), False),
        ('type', failure, dict(failure, type='other_cause'), False),
        ('message', failure, dict(failure, message='Request rejected'), False),
        ('extra', failure, dict(failure, param='input'), False),
        ('cause-removed', failure, dict(code='server_error', message=failure['message']), False),
        ('limit', limit, limit, True),
        ('filtered', limit, dict(reason='content_filter'), False),
        ('exhausted', {}, {}, True),
        ('reason-removed', limit, {}, False),
        ('reason-null', {}, dict(reason=None), False),
    ):
        field, state = ('error', 'failed') if 'code' in original else ('incomplete_details', 'incomplete')
        current = deepcopy(stream)
        current[-1]['type'] = 'response.' + state
        current[-1]['response'].update(status=state, completed_at=None, **{field:original})
        replay = deepcopy(current)
        replay[-1]['response'][field] = revised
        add(label, request, current, replay, valid)
    add('success', request, stream, stream, True)
    absent = deepcopy(stream)
    del absent[-1]['response']['error'], absent[-1]['response']['incomplete_details']
    add('absent', request, absent, stream, True)
    add('agent', multi, delegated, delegated, True, agents=True)
    for label in ('arguments', 'call-id'):
        replay = deepcopy(delegated)
        for event in replay:
            if event['sequence_number'] in (2, 3, 4, 5):
                item = event['item']
                if label == 'call-id':
                    item['call_id'] = 'call_changed'
                elif item['type'] == 'multi_agent_call':
                    item['arguments'] += ' '
        for item in replay[-1]['response']['output'][:2]:
            if label == 'call-id':
                item['call_id'] = 'call_changed'
            elif item['type'] == 'multi_agent_call':
                item['arguments'] += ' '
        add(label, multi, delegated, replay, False, agents=True)
    project_data = json.loads(gzip.decompress((root/'serve-program-choice-20261216/http.json.gz').read_bytes()))
    answer = project_data['answer']
    frames = [json.loads(line[5:]) for line in answer['body'].splitlines() if line.startswith('data:')]
    value = json.loads(project_data['saved']['body'])
    assert len(frames) == 18 and frames[-1]['response'] == value
    assert value['output'][-1]['content'][0]['text'] == '{"revision": 792}'
    add('typed', answer['request'], frames, frames, True)
    add('typed-raw', answer['request'], frames, frames, True)
    add('agent-raw', multi, delegated, delegated, True, agents=True)
    return cases

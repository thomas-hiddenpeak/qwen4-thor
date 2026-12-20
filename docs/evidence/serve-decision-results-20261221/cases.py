"""Offline projections of the registered-version questions and individual faults."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent/'serve-project-review-sdk-20261130/issued-six-sdk-wire.json'
RESULT = HERE.parent/'serve-decisions-http-20261123/result.json'
RECORD = HERE.parent/'serve-live-responses-http-20261123/result.json'
ACTOR = HERE.parents[2]/'tools/serve_live/decisions_sdk.mjs'


def mixed():
    result = json.loads(RESULT.read_bytes())
    assert hashlib.sha256(RECORD.read_bytes()).hexdigest() == result['input_records']['evidence']
    assert hashlib.sha256(ACTOR.read_bytes()).hexdigest() == result['sdk_actor_sha256']
    data = json.loads(RECORD.read_bytes())['observation']
    version = data['version']
    assert version == data['backend'] == 'rev426'
    # Rebuild the three questions from the pinned actor, retaining order.
    reply = result['sdk_results']['responses']['project']
    content = dict(type='input_json', data=dict(source='project acceptance record', default_version=version,
                                                backend_reply=data['backend']))
    questions = [
        dict(type='predicate', name='matches_record',
             instructions='The project evidence reports the default version as '+version+'.'),
        dict(type='choice', name='version', instructions='Select the default version reported in the evidence.',
             choices=[dict(value=v) for v in ('rev000', version, 'unknown')]),
        dict(type='score', name='agreement',
             instructions='Rate how well the reported backend reply matches the reported default version.',
             levels=[dict(label='different', description='Contradictory values'),
                     dict(label='unclear', description='Missing version'),
                     dict(label='match', description='Both version strings are identical')])]
    assert reply['answers'][1]['choice'] == version
    return dict(model=reply['model'], input=[dict(role='user', content=[content])], questions=questions), reply


def cases(tag):
    actor = json.loads(PROJECT.read_bytes())[tag]
    ok, bad = [r for r in actor['requests'] if r['path'] == '/v1/decisions']
    assert ok['status'] == 200 and bad['status'] == 400
    version = 'rev'+str(actor['revision'])
    assert version == ok['body']['input'][0]['content'][0]['data']['default_version']
    assert ok['reply']['answers'][0]['choice'] == version
    body, reply = mixed()
    rows = []

    def add(name, data=reply, want='reject', request=body, code=200, control=False, **headers):
        raw = data if isinstance(data, str) else json.dumps(data, separators=(',', ':'))
        rows.append(dict(name=name, request=request, raw=raw, code=code, control=control,
                         accessor=ok['accessor'], headers=headers, want=want))

    def altered(new, *path):
        result = deepcopy(reply)
        obj = result
        for key in path[:-1]:
            obj = obj[key]
        obj[path[-1]] = new
        return result

    add('project', ok['reply'], 'accepted', ok['body'])
    # The archived SDKs place the registered revision at different indices.
    for order in ('original', 'swapped'):
        prompt, result = deepcopy(ok['body']), deepcopy(ok['reply'])
        choices = prompt['questions'][0]['choices']
        answer = result['answers'][0]
        options = answer['probabilities']
        if order == 'swapped':
            choices[:2] = reversed(choices[:2])
            options[:2] = reversed(options[:2])
        for row, weight in zip(options, [0.5, 0.5, 0], strict=True):
            row['probability'] = weight
        answer.update(confidence=0.3, choice=options[0]['value'])
        add('tie-first-'+order, result, 'accepted', prompt)
        answer['choice'] = options[1]['value']
        add('tie-later-'+order, result, 'reject', prompt)
    add('repeat-choice', bad['reply'], 'blocked', bad['body'], 400)
    add('mixed', want='accepted')
    refusal = dict(type='refusal', name='matches_record')
    add('refusal', altered(refusal, 'answers', 0), 'accepted')
    add('refusal-with-score', altered(dict(refusal, probability=0), 'answers', 0))
    add('wrong-model', altered('wrong', 'model'))
    answers = reply['answers']
    short = dict(reply, answers=answers[:-1])
    add('short', short)
    add('control-short', short, 2, control=True)
    add('reverse', dict(reply, answers=answers[::-1]))
    add('type', altered('predicate', 'answers', 2, 'type'))
    add('name', altered('other', 'answers', 1, 'name'))
    add('predicate', altered(True, 'answers', 0, 'probability'))
    add('choice-order', altered(answers[1]['probabilities'][::-1], 'answers', 1, 'probabilities'))
    add('loser', altered('unknown', 'answers', 1, 'choice'))
    add('score-order', altered(answers[2]['probabilities'][::-1], 'answers', 2, 'probabilities'))
    add('score-label', altered('wrong', 'answers', 2, 'probabilities', 0, 'label'))
    add('short-options', altered(answers[1]['probabilities'][:-1], 'answers', 1, 'probabilities'))
    add('wrong-score', altered(0, 'answers', 2, 'score'))
    add('mass', altered(0.1, 'answers', 2, 'probabilities', 0, 'probability'))
    add('negative', altered(-0.1, 'answers', 0, 'probability'))
    add('confidence', altered(1, 'answers', 1, 'confidence'))
    add('total', altered(1, 'usage', 'total_tokens'))
    add('reasoning', altered(1, 'usage', 'output_tokens_details', 'reasoning_tokens'))
    add('cache', altered(620, 'usage', 'input_tokens_details', 'cached_tokens'))
    add('answers-vs-tokens', dict(reply, usage=dict(reply['usage'], output_tokens=2, total_tokens=621)))
    raw = json.dumps(reply, separators=(',', ':'))
    add('duplicate', raw[:-1] + r',"answ\u0065rs":[]}')
    add('partial', code=206)
    add('control-partial', want=3, code=206, control=True)
    add('range', **{'content-range':'bytes 0-1/20'})
    add('incomplete', raw[:-1])
    add('usage-precision', raw.replace('"output_tokens":3', '"output_tokens":3.00000000000000001'))
    add('score-index-precision', raw.replace('"value":0', '"value":1e-400'))
    add('probability-precision', raw.replace(str(answers[0]['probability']), '1.00000000000000001'))
    add('disconnect', code=0, want='lost')
    add('redirect', code=307, want='307', location='/v1/other')
    for status in (401, 429, 503):
        add(str(status), '{"error":{"code":"fixture"}}', str(status), code=status)
    assert len(rows) == len({r['name'] for r in rows})
    return rows

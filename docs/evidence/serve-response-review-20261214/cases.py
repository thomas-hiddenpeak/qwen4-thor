"""Project only public response bodies and the submitted review options."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
ARCHIVE = HERE.parent / 'serve-moderation-business-20261110'
NAMES = ('tool', 'follow', 'score', 'input_block', 'output_block',
         'combined', 'background', 'prewarm', 'score-failure')


def originals():
    for name in NAMES:
        # Never copy HTTP headers or credentials from the acceptance driver.
        key = 'background-create' if name == 'background' else name
        body = json.loads((ARCHIVE / (key + '.request.json')).read_bytes())['request']
        options = {k: body[k] for k in ('moderation', 'prompt_cache_options') if k in body}
        raw = (ARCHIVE / (name + '.wire')).read_bytes()
        if body.get('stream'):
            events = [json.loads(line[6:]) for line in raw.splitlines() if line.startswith(b'data: {')]
            assert [ev['sequence_number'] for ev in events] == list(range(len(events)))
            value = events[-1]['response']
        else:
            events, value = [], json.loads(raw)
        yield name, dict(request=options, events=events, resource=value, valid=True,
                         wire_sha256=sha256(raw).hexdigest())


def cases():
    rows = dict(originals())
    assert set(rows) == set(NAMES)
    assert rows['follow']['resource']['previous_response_id'] == rows['tool']['resource']['id']
    assert rows['prewarm']['resource']['output'] == []
    assert rows['input_block']['resource']['usage']['total_tokens'] == 0

    def make(name, base='tool', valid=False):
        case = rows[name] = deepcopy(rows[base])
        del case['wire_sha256']
        case['valid'] = valid
        return case['resource']

    value = make('unreviewed', valid=True)
    rows['unreviewed']['request'] = {'moderation': None}
    del value['moderation'], value['q4t_moderation_usage']
    value = make('dropped')
    del value['moderation'], value['q4t_moderation_usage']
    del make('missing-usage')['q4t_moderation_usage']
    del make('missing-reports')['moderation']
    make('invalid-direction')['moderation']['output'] = None
    make('missing-score')['moderation']['input']['category_scores'].pop('violence')
    hit = make('partial-input')['moderation']['input']
    for field in ('categories', 'category_scores', 'category_applied_input_types'):
        del hit[field]['harassment']
    make('invalid-score')['moderation']['output']['category_scores']['violence'] = 1.1
    make('false-summary')['moderation']['input']['flagged'] = True
    make('bad-modality')['moderation']['output']['category_applied_input_types']['hate'] = ['image']
    make('repeated-modality')['moderation']['input']['category_applied_input_types']['hate'] = ['text'] * 2
    make('model-disagreement')['moderation']['output']['model'] = 'different'
    make('bad-total')['q4t_moderation_usage']['total_tokens'] += 1
    make('counter-type')['q4t_moderation_usage']['model_steps'] = True
    make('extra-step')['q4t_moderation_usage']['model_steps'] = 3
    make('lost-step')['q4t_moderation_usage']['model_steps'] = 1
    cost = make('overspend')['q4t_moderation_usage']
    cost.update(output_tokens=1025, total_tokens=cost['input_tokens'] + 1025)
    make('block-error')['moderation']['output'] = rows['score-failure']['resource']['moderation']['output']
    make('bad-error', 'score-failure')['moderation']['output']['message'] = ''
    make('output-not-reviewed', 'prewarm')
    del rows['output-not-reviewed']['request']['prompt_cache_options']
    make('prewarm-output', 'prewarm')['output'] = rows['tool']['resource']['output']
    make('filtered-tool', 'output_block')['output'] = rows['tool']['resource']['output']
    make('filtered-audio', 'input_block')['q4t_audio'] = {'data': 'AAAA'}
    make('unfiltered-status', 'output_block')['incomplete_details']['reason'] = 'max_output_tokens'
    make('input-work', 'input_block')['usage'] = rows['score']['resource']['usage']
    make('claim-block-without-flag', 'output_block')['moderation']['output'] = (
        rows['tool']['resource']['moderation']['output'])
    make('unfiltered-call')['moderation']['output'] = rows['output_block']['resource']['moderation']['output']
    make('unfiltered-call-score', valid=True)['moderation']['output'] = (
        rows['output_block']['resource']['moderation']['output'])
    rows['unfiltered-call-score']['request']['moderation']['policy']['output']['mode'] = 'score'
    make('aliased-review', valid=True)
    rows['aliased-review']['request']['moderation']['model'] = 'alias'
    make('filtered-prefix', 'output_block')
    seq = rows['filtered-prefix']['events']
    seq.insert(-1, deepcopy(rows['tool']['events'][2]))
    seq[-1]['sequence_number'] += 1
    assert seq[2]['type'] == 'response.output_item.added'
    return rows


if __name__ == '__main__':
    print(json.dumps(cases()))

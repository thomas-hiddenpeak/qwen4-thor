"""One stored project lookup with independently varied terminal fields."""
from copy import deepcopy
import json
from pathlib import Path
import runpy

PRIOR = Path(__file__).resolve().parent.parent / 'serve-replay-diagnostics-20261222'


def rows():
    previous = runpy.run_path(str(PRIOR / 'fixtures.py'))
    cases = previous['rows']()
    wire = previous['wire']
    source = cases['standard/suffix/success']
    events = [json.loads(line[5:]) for line in source['full'].splitlines()
              if line.startswith('data:')]
    resource = events[-1]['response']
    usage = resource['usage']
    assert usage['total_tokens'] == 429 and resource['temperature'] == 0

    def add(label, before, after, valid=False):
        first, second = deepcopy(events), deepcopy(events)
        first[-1]['response'].update(before)
        second[-1]['response'].update(after)
        for mode in ('suffix', 'lookup'):
            for family in ('standard', 'beta'):
                prefix = f'{family}/{mode}/'
                row = cases[prefix + 'success']
                initial = first[-1:] if mode == 'suffix' else first[1:2]
                assert prefix + label not in cases
                cases[prefix + label] = dict(row, wire=wire(initial), full=wire(second),
                                             saved=json.dumps(first[-1]['response']), valid=valid)

    # Every altered token ledger still adds up. The original request has no
    # explicit sampling or reasoning settings, so the server resolves them.
    for label, delta in (
        ('input', dict(input_tokens=380, total_tokens=430)),
        ('output', dict(output_tokens=51, total_tokens=430)),
        ('same-total', dict(input_tokens=380, output_tokens=49)),
        ('cached', dict(input_tokens_details=dict(cached_tokens=1, cache_write_tokens=0))),
        ('written', dict(input_tokens_details=dict(cached_tokens=0, cache_write_tokens=1))),
        ('missing-writes', dict(input_tokens_details=dict(cached_tokens=0))),
        ('reasoned', dict(output_tokens_details=dict(reasoning_tokens=1))),
    ):
        add(label, {}, dict(usage=dict(usage, **delta)))
    add('counts-raw', dict(usage=dict(reversed(list(usage.items())))), {}, True)
    add('legacy-counts', dict(usage=dict(usage, input_tokens_details=dict(cached_tokens=0))),
        dict(usage=dict(usage, input_tokens_details=dict(cached_tokens=0))), True)

    end = resource['completed_at']
    add('timing', {}, dict(completed_at=end + 1))
    add('no-end', {}, dict(completed_at=None))
    add('numbers-raw', dict(completed_at=float(end), temperature=-0.0, top_p=1.0), {}, True)
    add('fractions-raw', dict(completed_at=end + 0.25, temperature=0.75),
        dict(completed_at=end + 0.25, temperature=0.75), True)
    add('optional-raw', dict(prompt_cache_key=None, safety_identifier=None), {}, True)
    add('order-raw', dict(reasoning=dict(reversed(list(resource['reasoning'].items())))), {}, True)
    add('retention', dict(prompt_cache_retention='in-memory'),
        dict(prompt_cache_retention='in_memory'), True)
    add('cache-policy', dict(prompt_cache_retention='in_memory'), dict(prompt_cache_retention='24h'))
    for key, value in dict(instructions='Use the saved release.', temperature=0.5, top_p=0.8,
                           max_output_tokens=193, top_logprobs=1, truncation='auto',
                           reasoning=dict(resource['reasoning'], effort='high'),
                           service_tier='auto', prompt_cache_key='release-check',
                           prompt_cache_options=dict(prewarm=False), user='reader',
                           safety_identifier='example').items():
        add(key, {}, {key: value})

    error = dict(type='error', code='service_unavailable', message='No score')
    review = dict(moderation=dict(input=error, output=error),
                  q4t_moderation_usage=dict(input_tokens=3, output_tokens=1,
                                            total_tokens=4, model_steps=1))
    add('review-raw', review, review, True)
    add('review-cost', review, dict(review, q4t_moderation_usage=dict(
        input_tokens=4, output_tokens=1, total_tokens=5, model_steps=1)))
    add('review-result', review, dict(review, moderation=dict(
        input=error, output=dict(error, code='timeout'))))
    return cases

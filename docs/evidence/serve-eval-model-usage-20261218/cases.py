"""Run counters are service aggregates. Dataset sample.usage is not their source."""
import gzip
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCES = (
    'serve-eval-client-contract-20261207/wire.json.gz',
    'serve-eval-label-selection-20261207/capacity-wire.json.gz',
    'serve-eval-label-selection-20261207/eval-label-retained-switch-wire.json.gz',
    'serve-eval-pass-threshold-20261217/wire.json.gz',
    'serve-eval-write-recovery-20261217/wire.json.gz',
)


def runs(entry):
    if isinstance(entry, dict):
        if entry.get('object') == 'eval.run':
            yield entry
        else:
            for name, value in entry.items():
                if name.endswith('.wire') and isinstance(value, str) and value.startswith('{'):
                    value = json.loads(value)
                yield from runs(value)
    elif isinstance(entry, list):
        for value in entry:
            yield from runs(value)


def fixture():
    captures = [json.loads(gzip.decompress((HERE.parent/name).read_bytes())) for name in SOURCES]
    wire = captures[-1]
    lookup = json.loads(wire['run-lookup.wire'])
    final = json.loads(wire['run-final.wire'])
    request = json.loads(wire['run.request'])
    for key in ('run-lookup','run-final'):
        assert json.loads(wire[key+'.request']) == dict(request, q4t_replay_only=True)
    assert lookup['id'] == final['id'] and lookup['per_model_usage'] is None
    row, = final['per_model_usage']
    assert row['invocation_count'] == 1 and row['total_tokens'] == 88
    embedding, = json.loads(captures[-2]['test-poll2.wire'])['per_model_usage']
    assert embedding['invocation_count'] == 2 and embedding['completion_tokens'] == 0

    history = list(runs(captures))
    unique = {json.dumps(r, sort_keys=True):r for r in history}
    assert len(history)==99 and len(unique)==53
    examples = []

    def add(label, run, accept, routes=('detail','list','lookup')):
        for route in routes:
            examples.append(dict(name=label+'/'+route, route=route, run=run, accept=accept))

    for index, key in enumerate(sorted(unique)):
        add('native/'+str(index), unique[key], True, ('detail','list'))
    add('original/first', lookup, True, ('lookup',))
    add('original/final', final, True, ('lookup',))
    for label, usage in {
            'mixed':[row, embedding], 'nullable':None, 'empty':[],
            'cache':[dict(row, cached_tokens=row['prompt_tokens'])],
            'boundary':[dict(row, invocation_count=2**53-1, prompt_tokens=2**53-4,
                             total_tokens=2**53-1, cached_tokens=2**53-4)],
            'future':[dict(row, vendor_extension={'version':1})],
            'names':[dict(row, model_name='constructor'), dict(row, model_name='__proto__')],
    }.items():
        add('valid/'+label, dict(final, per_model_usage=usage), True)
    raw = dict(row)
    raw['run_model_name'] = raw.pop('model_name')
    bad = {
        'empty-name':[dict(row,model_name='')], 'duplicate':[row,dict(row)],
        'bad-second':[row,dict(embedding,total_tokens=0)], 'second-duplicate':[row,embedding,row],
        'bad-sum':[dict(row,total_tokens=89)], 'bad-cache':[dict(row,cached_tokens=86)],
        'negative-prompt':[dict(row,prompt_tokens=-1,total_tokens=2)],
        'negative-output':[dict(row,completion_tokens=-1,total_tokens=84)],
        'negative-cache':[dict(row,cached_tokens=-1)], 'negative-total':[dict(row,total_tokens=-1)],
        'no-invocations':[dict(row, invocation_count=0)], 'negative-invocations':[dict(row,invocation_count=-1)],
        'unsafe-invocations':[dict(row,invocation_count=2**53)],
        'unsafe-total':[dict(row,prompt_tokens=2**53-3,total_tokens=2**53)],
        'unsafe-prompt':[dict(row,prompt_tokens=2**53,total_tokens=2**53+3)],
        'unsafe-output':[dict(row,completion_tokens=2**53,total_tokens=2**53+85)],
        'unsafe-cache':[dict(row,cached_tokens=2**53)],
        'fraction':[dict(row,completion_tokens=3.5)], 'boolean':[dict(row,invocation_count=True)],
        'sdk-alias':[raw], 'alias-shadow':[dict(row,run_model_name='other')],
    }
    for label, usage in bad.items():
        add('invalid/'+label, dict(final, per_model_usage=usage), False)
    assert len(examples)==len({v['name'] for v in examples})==192
    return dict(rows=examples, request=request, key='run',
                caps=dict(evals=json.loads(wire['capabilities.wire'])['evals']))


def verdicts():
    data = fixture()
    final = next(r['run'] for r in data['rows'] if r['name']=='original/final/lookup')
    source = json.loads(gzip.decompress((HERE.parent/SOURCES[-2]).read_bytes()))
    ok = json.loads(source['control-page.wire'])['data'][0]
    failed = json.loads(source['detail.wire'])
    assert ok['status']=='pass' and failed['status']=='fail'
    assert ok['results'] and ok['results'][0]['passed'] is True
    rows = []

    def add(label, obj, accept=False):
        routes = ['detail','list']
        if obj['object']=='eval.run':
            routes.append('lookup')
        for route in routes:
            rows.append(dict(name=label+'/'+route, run=obj, route=route, accept=accept))

    add('native/pass',ok,True)
    add('native/fail',failed,True)
    add('valid/partial',dict(failed,status='error',results=failed['results'][:1],
        sample=dict(failed['sample'],error=dict(code='invalid_request',message='grade error'))),True)
    add('valid/failed',dict(final,status='failed',error=dict(code='invalid_request',message='input')),True)
    for label, value in (('unknown','other'),('empty','')):
        add('invalid/run-'+label,dict(final,status=value))
        add('invalid/grade-'+label,dict(failed,status=value))
    for label, value in (('bool',True),('text','1')):
        add('invalid/count-'+label,dict(final,result_counts=dict(total=value,passed=1,failed=0,errored=0),
            per_testing_criteria_results=None))
        add('invalid/criterion-'+label,dict(final,result_counts=dict(total=1,passed=1,failed=0,errored=0),
            per_testing_criteria_results=[dict(testing_criteria='score',passed=value,failed=0)]))
    for label, change in (('number',dict(passed=1)), ('text',dict(passed='true')),
                          ('boolean-score',dict(score=True)), ('text-score',dict(score='1.0'))):
        add('invalid/grade-'+label,dict(ok,results=[dict(ok['results'][0],**change)]))
    assert len(rows)==len({r['name'] for r in rows})==39
    return dict(data, rows=rows)

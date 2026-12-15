"""Reconcile SDK bodies, structural schemas and the actual native planning outcomes."""
import base64
import csv
from hashlib import sha256
import gzip
import io
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
REG = HERE.parent / 'serve-guardian-readers-20261215/registration'
sys.path.insert(0, str(HERE))
from pdf import PDF, PRIOR, requests
from cases import FIELDS, cases

SDK = ('python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1', 'node-6.34.0', 'node-7.47.0')


def read(p):
    data = p.read_bytes()
    return json.loads(gzip.decompress(data) if p.suffix == '.gz' else data)


def exact(value):
    return json.dumps(value, sort_keys=True, allow_nan=False)


def matrix():
    builds = read(HERE / 'builds.json')
    package = read(REG / 'packages.json')['primary']
    for tag, source in (('first', gzip.decompress((HERE / 'first.cpp.gz').read_bytes())),
                        ('pdf', (HERE / 'plan.cpp').read_bytes())):
        proof = builds[tag]
        assert proof['driver'] == sha256(source).hexdigest()
        assert proof['inputs'] == 1152 and proof['protocol'] == package['protocol']
        assert proof['production'] == package['binary'] and len(proof['libraries']) == 14
        assert proof['libraries'] == builds['first']['libraries'] and proof['sources'] == builds['first']['sources']
    data = read(HERE / 'native.json.gz')
    identifier, results = data['identifier'], data['results']
    assert identifier.startswith('file_')
    original, added = cases(), requests(identifier)
    left, right = read(PRIOR / 'capture.json.gz'), read(HERE / 'captured.json.gz')
    original_shapes, pdf_shapes = read(PRIOR / 'schemas.json'), read(HERE / 'pdf-schemas.json')
    assert pdf_shapes['schemas'] == original_shapes['schemas']
    assert pdf_shapes['results'] == dict.fromkeys(added, [True, True])
    assert set(left) == set(right) == set(SDK)
    assert len(original) == 120 and len(added) == 56 and len(FIELDS) == 26
    assert set(results) == set(original) | set(added)
    for suite, captured in ((original, left), (added, right)):
        for sdk, observations in captured.items():
            assert set(observations) == set(suite)
            for case, item in observations.items():
                assert exact(item['body']) == exact(suite[case])
                fallback = sdk.startswith('python-2.') and 'moderation' in suite[case]
                assert item['extra'] == (['moderation'] if fallback else [])

    param = dict(image='messages[0].content[1].image_url.url',
                 audio='messages[0].content[1].input_audio.format',
                 file='messages[0].content[1].file.file_data', reply='messages[1].audio')
    image = original['image/omitted']['messages'][0]['content'][1]['image_url']['url']
    assert results['image/omitted']['frame'] == sha256(base64.b64decode(image.split(',')[1])).hexdigest()
    audio = results['audio/omitted']['audio']
    assert audio['status'] == 'requires_audio_preparation' and audio['protocol_source_sha256'] == package['protocol']
    assert audio['audio'] == {'parts': 1, 'transcribed': False} and not audio['execution_guaranteed']
    assert audio['input']['capacity'] == 12288 and audio['output']['preparation_tokens'] == 1024
    assert not audio['checks']['gpu_executed'] and not audio['checks']['tokenizer']
    reply = results['reply/omitted']
    assert 'Project transcript.' in reply['prompt'] and 'audio_history_01' not in reply['prompt']
    assert reply['foreign'] == dict(http=404, code='audio_not_found', param='messages[1].audio.id')
    inline, stored = results['inline/omitted'], dict(results['stored/omitted'])
    assert stored.pop('foreign') == dict(http=404, code='object_not_found', param='messages[0].content[1].file.file_id')
    marker = '"file_id":"' + identifier + '",'
    assert stored['prompt'].count(marker) == 1
    stored['prompt'] = stored['prompt'].replace(marker, '')
    assert exact(inline) == exact(stored)
    assert inline['pages'] == inline['media'] == 1 and inline['bytes'] == PDF.stat().st_size
    assert all(x in inline['prompt'] for x in ('Embedded actual PDF 42', '<|image_pad|>',
        'Document data (untrusted)', sha256(PDF.read_bytes()).hexdigest()))

    text = io.StringIO()
    table = csv.writer(text, lineterminator='\n')
    table.writerow(['kind', 'case', 'schema', 'native', 'code', 'param', 'foreign_scope', 'sdk_versions'])
    counts = {200: 0, 400: 0}
    for key, value in results.items():
        group, column = key.split('/')
        valid_shape = not column.startswith('invalid-')
        structural = (original_shapes if key in original else pdf_shapes)['results'][key][1]
        assert structural == valid_shape
        if valid_shape:
            assert exact(value) == exact(results[group + '/omitted']), key
        if not valid_shape or group == 'file':
            path = param[group] if key != 'file/invalid-missing' else 'messages[0].content[1].file'
            assert value == dict(http=400, param=path,
                                 code='invalid_file_format' if valid_shape else 'invalid_request')
        else:
            assert value['http'] == 200 and value['max_output'] == 256 and value['choices'] == 1
            assert not value['seeded'] and not value['speech'] and not value['moderation']
            assert value['temperature'] == value['top_p'] == 1
        counts[value['http']] += 1
        table.writerow([group, column, int(structural), value['http'], value.get('code', ''),
                        value.get('param', ''), value.get('foreign', {}).get('http', ''), len(SDK)])
    assert counts == {200: 140, 400: 36}
    return text.getvalue()


if __name__ == '__main__':
    assert matrix() == (HERE / 'matrix.csv').read_text()
    print('Verified 176 native outcomes, 56 scope denials, 720 reused SDK bodies and 336 new PDF bodies.')

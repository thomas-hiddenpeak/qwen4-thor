"""Preserve recorded IDs and text. Reconstruct pages and inject second-page failures."""
from hashlib import sha256
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ARCHIVE = HERE.parent/'serve-responses-sdk-business-20261128'


def cases():
    raw = (ARCHIVE/'requests.json').read_bytes()
    assert sha256(raw).hexdigest() == json.loads((ARCHIVE/'business.json').read_bytes())['request_evidence_sha256']
    records = json.loads(raw)
    probes = []

    def message(item):
        row = dict(id=item['id'], type='message', role=item['role'],
                   content=[dict(type='input_text', text=t) for t in item['text']])
        return dict(object='list', data=[row], first_id=row['id'], last_id=row['id'], has_more=item['more'])

    for beta in (False, True):
        reader = next(r['reader'] for r in records if r['reader']['beta'] is beta)
        rid = reader['requests'][2]['path'].split('/')[3]
        front, back = map(message, reader['pages'])
        assert front['has_more'] and not back['has_more']
        assert 'after='+front['last_id'] in reader['requests'][3]['query']

        def add(label, code=200, val=back, *, start=False, multi=False, reverse=False):
            options = dict(order='desc' if reverse else 'asc', limit=1,
                           include=['file_search_call.results', 'web_search_call.results'])
            probes.append(dict(name=('beta/' if beta else 'regular/')+label, id=rid, beta=beta,
                               code=code, raw=json.dumps(val), query=options, after=not start,
                               save=label == 'first', multi=multi))

        add('first', val=front, start=True)
        add('lost', 0)
        add('explicit', val=back)
        for code, error in [(307,'redirect'), (400,'invalid_request'), (401,'unauthorized'),
                            (403,'forbidden'), (404,'object_not_found'), (429,'rate_limit_exceeded'),
                            (503,'response_read_memory_exhausted')]:
            add(str(code), code, dict(error=dict(message='fixture', code=error)))
        add('multi', multi=True)
        add('wrong-cursor', val=dict(back, last_id=front['last_id']))
        add('repeated', val=front)
        add('reverse', val=dict(back, has_more=True), start=True, reverse=True)
    return probes

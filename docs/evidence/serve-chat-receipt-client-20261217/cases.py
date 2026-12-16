"""Recorded inputs and mutations. No live connection or model execution."""
from copy import deepcopy
import gzip
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parent / 'serve-chat-creation-receipt-20261217'


def cases():
    with gzip.open(SOURCE / 'observation.json.gz') as f:
        b = json.load(f)['after']['business']
    requests = {r['name']: r for r in b['requests']}
    rows = []
    for name, mode, lookup in [
        ('json-0', 'json', False), ('json-explicit', 'json', True),
        ('sse-0', 'sse', False), ('sse-explicit', 'sse', True),
        ('tool-first', 'tool', False), ('tool-lookup', 'tool', True),
        ('answer-first', 'answer', False), ('answer-lookup', 'answer', True),
        ('missing', 'json', True), ('deleted', 'json', True), ('foreign-query', 'json', True)
    ]:
        r = requests[name]
        sent = json.loads(r['body'])
        assert sent.get('q4t_replay_only', False) is lookup
        body = {k:v for k,v in sent.items() if k != 'q4t_replay_only'}
        assert r['method'] == 'POST' and r['path'] == '/v1/chat/completions'
        raw = b['wire'][name]
        if r['status'] == 409:
            assert json.loads(raw)['error']['code'] == 'stored_write_outcome_unknown'
            expected = 'unknown'
        else:
            assert r['status'] == 200
            expected = ('792' if mode == 'answer' else
                        b['reads'][0]['call_id'] if mode == 'tool' else '42')
        rows.append(dict(name=name, mode=mode, raw=raw, status=r['status'],
                         media=r['headers']['content-type'], original=body, sent=sent,
                         key=r['stored'], lookup=lookup, id=b['ids'][mode], expected=expected,
                         sends=1, pin=None))
    saved = {r['name']:r for r in rows}
    def variant(source, name, sends=1, **changes):
        row = deepcopy(saved[source])
        row.update(name=name, expected='invalid', sends=sends, **changes)
        rows.append(row)
        return row
    for mode in ('json', 'sse', 'tool', 'answer'):
        source = next(r for r in saved.values() if r['mode']==mode and r['lookup'])
        variant(source['name'], mode+'-wrong-pin', pin=b['ids']['sse' if mode=='json' else 'json'])
        variant(source['name'], mode+'-wrong-model', raw=source['raw'].replace(
            source['original']['model'], 'another-served-model'))
        variant(source['name'], mode+'-non-generated', raw=source['raw'].replace(source['id'], 'other'))
        variant(source['name'], mode+'-partial', status=206)
    for source in ('sse-explicit','tool-lookup'):
        variant(source, source+'-cut', raw=saved[source]['raw'].split('data: [DONE]')[0])
    tool=saved['tool-lookup']
    variant('tool-lookup','tool-changed',raw=tool['raw'].replace('read_release_record','other'))
    variant('tool-lookup','tool-unsupported',sends=0,unsupported=True)
    variant('answer-lookup','caller-marker',sends=0)['original']['q4t_replay_only']=False
    variant('json-0','no-store',sends=0)['original']['store']=False
    variant('sse-explicit','invalid-key',sends=0,key='a,b')
    return dict(caps=b['wire']['capabilities'],rows=rows)

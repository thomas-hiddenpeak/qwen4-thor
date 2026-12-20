"""Replay one captured list. The remaining pages and failures are derived controls."""
from hashlib import sha256
import json
from pathlib import Path
import tarfile

ORIGIN = Path(__file__).resolve().parent.parent/'serve-tool-discovery-business-20261113'


def cases():
    archive = ORIGIN/'business.tar.gz'
    assert sha256(archive.read_bytes()).hexdigest() == json.loads((ORIGIN/'sha256.json').read_bytes())[archive.name]
    with tarfile.open(archive) as stream:
        request = json.load(stream.extractfile('business-02/conversation-items.request.json'))
        wire = stream.extractfile('business-02/conversation-items.wire').read().decode()
    assert request['action'] == 'conversation_items'
    items = json.loads(wire)['data']
    assert len(items) == 6 and items[1]['type'] == 'tool_search_call'
    records = []

    def add(name, *, data=None, more=False, code=200, error=None, save=False, start=False,
            direction='asc', raw=None):
        query = dict(limit=2, order=direction, include=['file_search_call.results'])
        if raw is not None:
            query = request['query']
        elif data is not None:
            raw = json.dumps(dict(object='list', data=data, has_more=more,
                                  first_id=data[0]['id'] if data else '', last_id=data[-1]['id'] if data else ''))
        else:
            detail = dict(code=error, message='fixture', type='invalid_request_error')
            if name == 'removed':
                detail.update(param='after', message='Cursor does not belong to this item list')
            raw = json.dumps(dict(error=detail))
        records.append(dict(id=request['id'], name=name, code=code, raw=raw, query=query, save=save, start=start))

    add('captured', raw=wire, start=True)
    add('first', data=items[:2], more=True, save=True, start=True)
    add('lost', code=0)
    for code, label in [(307,'redirect'), (400,'invalid_request'), (401,'unauthorized'),
                        (403,'forbidden'), (404,'object_not_found'), (429,'rate_limit_exceeded'),
                        (503,'conversation_read_memory_exhausted')]:
        add('removed' if code == 400 else str(code), code=code, error=label)
    add('explicit', data=items[2:4], more=True, save=True)
    add('last', data=items[4:], save=True)
    add('empty', data=[])
    add('appended', data=[dict(items[0], id='item_appended')])
    add('reattached', data=[items[1]])
    add('mixed', data=[dict(items[0], id='item_appended'), items[3]])
    add('descending', data=items[-1:-3:-1], more=True, start=True, direction='desc')
    return records

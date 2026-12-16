"""Rebuild web tool views from historical Responses, without opening a URL."""
from copy import deepcopy
import json
from pathlib import Path
import tarfile

EVIDENCE = Path(__file__).resolve().parent.parent
IMAGES = EVIDENCE / 'serve-web-search-image-results-20261209/native-http.tar.gz'
CITATIONS = EVIDENCE / 'serve-web-search-business-20261117/records.tar.gz'
SOURCES = 'web_search_call.action.sources'
RESULTS = 'web_search_call.results'


def cases():
    rows = {}

    def add(name, request, response, events=None, *, get=None, fallback=False, valid=True, resume=False):
        assert name not in rows
        rows[name] = deepcopy(dict(request=request, response=response, events=events, get=get,
                                   fallback=fallback, resume=resume, valid=valid))

    def stream(archive, key):
        return [json.loads(x[5:]) for x in archive.extractfile(key).read().splitlines() if x.startswith(b'data: {')]

    with tarfile.open(IMAGES) as t:
        for role in ('fallback', 'primary'):
            def load(name):
                return json.load(t.extractfile(role + '/' + name))

            q = load('create.request.json')
            hidden = load('get-default.wire')
            source = load('sources-only.wire')
            images = load('get-included.wire')
            create = stream(t, role + '/create.wire') if q['stream'] else None
            created = create[-1]['response'] if create else load('create.wire')
            add(role + '-create', q, created, create)
            add(role + '-sources', q, source, get=[SOURCES])
            add(role + '-images', q, images, get=[RESULTS])
            add(role + '-hidden', dict(q, include=[RESULTS]), load('get-default.wire'), get=[])
            for name, keys in [('default', []), ('included', [RESULTS])]:
                events = stream(t, role + '/replay-' + name + '.wire')
                response = events[-1]['response']
                assert response['id'] == images['id'] and response['output'] == (images if keys else hidden)['output']
                add(role + '-' + name + '-stream', q, response, events, get=keys)
            add(role + '-suffix', q, images, events[2:], get=[RESULTS], resume=True)
            add(role + '-lookup', q, images, events[:7], get=[RESULTS], fallback=True)
    assert events[6]['item'] == images['output'][0]
    add('missing-images', q, hidden, get=[RESULTS], valid=False)
    add('missing-sources', q, hidden, get=[SOURCES], valid=False)
    add('leaked-images', q, images, get=[], valid=False)
    add('leaked-sources', q, source, get=[], valid=False)
    both = deepcopy(images)
    both['output'][0]['action'] = deepcopy(source['output'][0]['action'])
    add('both', q, both, get=[SOURCES, RESULTS])
    for label, field, value in [('related', 'source_website_url', 'https://example.com/unrelated'),
                                ('scheme', 'image_url', 'data:image/png;base64,AA=='),
                                ('caption', 'caption', ''), ('kind', 'type', 'image')]:
        changed = deepcopy(both)
        changed['output'][0]['results'][0][field] = value
        add('image-' + label, q, changed, get=[SOURCES, RESULTS], valid=False)
    for label, change in [('caption-off', dict(image_settings=dict(caption=False))),
                          ('no-images', dict(search_content_types=['text'], image_settings=None)),
                          ('blocked', dict(filters=dict(blocked_domains=['127.0.0.1'])))]:
        narrowed = deepcopy(q)
        narrowed['tools'][0].update(change)
        if label == 'no-images':
            del narrowed['tools'][0]['image_settings']
        add(label, narrowed, images, get=[RESULTS], valid=False)
    for label in ('extra-hit', 'query', 'too-many', 'too-long', 'source-url', 'source-type', 'action'):
        changed = deepcopy(both)
        item = changed['output'][0]
        action = item['action']
        if label == 'extra-hit':
            item['results'] *= 2
        elif label == 'query':
            action['query'] = 'not the first query'
        elif label == 'too-many':
            action['queries'] *= 17
        elif label == 'too-long':
            action['queries'].append('汉' * 5462)
        elif label == 'action':
            action['type'] = 'find_in_page'
        elif label == 'source-type':
            action['sources'][0]['type'] = 'file'
        else:
            action['sources'][0]['url'] = 'bad'
        add(label, q, changed, get=[SOURCES, RESULTS], valid=False)
    for field in ['initial', 'queries', 'image_url', 'caption', 'source_website_url', 'sources']:
        changed = deepcopy(events)
        selected = [RESULTS]
        target = images
        if field == 'sources':
            target = source
            selected = [SOURCES]
            changed[2]['item']['action']['sources'] = []
            changed[6]['item'] = deepcopy(source['output'][0])
            changed[-1]['response'] = source
            add('source-stream', q, source, changed, get=selected)
            changed[6]['item']['action']['sources'][0]['url'] = 'https://example.com/other'
        elif field in ('initial', 'queries'):
            action = changed[2 if field == 'initial' else 6]['item']['action']
            action['query'] = action['queries'][0] = 'different query'
        else:
            changed[6]['item']['results'][0][field] = 'https://example.com/changed'
        add('sse-' + field, q, target, changed, get=selected, valid=False)
        add('resume-' + field, q, target, changed[2:], get=selected, resume=True, valid=False)
        add('lookup-' + field, q, target, changed[:7], get=selected, fallback=True, valid=False)
    with tarfile.open(CITATIONS) as t:
        def load(name):
            return json.load(t.extractfile('business-03/' + name))

        body = load('included.request.json')['request']
        page = load('included.wire')
        add('cite', body, page)
        add('cite-hidden', body, load('stored-hidden.wire'), get=[])
        hidden_events = stream(t, 'business-03/offline.wire')
        add('cite-stream', load('offline.request.json')['request'], hidden_events[-1]['response'], hidden_events)
        for field in ('url', 'start_index', 'end_index', 'origin'):
            changed = deepcopy(page)
            ref = changed['output'][-1]['content'][0]['annotations'][0]
            if field == 'origin':
                changed['output'][0]['action']['sources'][0]['url'] = 'https://example.com/different'
            elif field == 'url':
                ref['url'] = 'https://example.org/'
            else:
                ref[field] -= 1
            add('cite-' + field, body, changed, valid=False)
    return rows

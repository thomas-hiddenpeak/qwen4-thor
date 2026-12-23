"""Bind the two official Beta selectors to completed SDK streams on the device."""
import argparse
import base64
import json
from pathlib import Path
import re
from urllib.parse import parse_qsl

from .agent_registry_business import GENERIC, MODEL
from .producer_sdk_evidence import require
from .render_sdk_matrix import CATALOG
from .sdk_business_evidence import responses
from .session_speech_business import digest, frames


CREATE = ('POST', '/responses?beta=true')
READ = ('GET', '/responses/{response_id}?beta=true')
MEDIA = {('POST', '/images/edits'), ('POST', '/images/generations')}


def official_operations(blob):
    """Extract only method, path and SSE status codes from the exact upstream snapshot."""
    from .session_speech_evidence import streaming_operations
    require(digest(blob) == json.loads(CATALOG.read_bytes())['official_openapi_sha256'],
            'official OpenAPI snapshot differs from the SDK catalogue')
    return [dict(method=m, path=p, statuses=statuses)
            for (m, p), statuses in sorted(streaming_operations(json.loads(blob)).items())]


def request(sdk, publication):
    source = {key: publication[key] for key in ('publication_revision', 'primary')}
    return dict(model=MODEL, temperature=0, max_output_tokens=64, reasoning={'effort': 'none'},
                stream=True, store=True, metadata={'sdk': sdk},
                input='Return just the integer publication_revision from this q4t release record.\n' +
                      json.dumps(source))


def archived(evidence):
    directory = evidence / 'serve-responses-sdk-business-20261128'
    receipt, wire = (directory / name for name in ('business.json', 'requests.json'))
    proof = json.loads(receipt.read_bytes())
    require(digest(wire.read_bytes()) == proof['request_evidence_sha256'], 'archived Beta capture differs')
    scenarios = json.loads(wire.read_bytes())
    revision, _, _ = responses(proof, scenarios)
    observed = []
    for case in scenarios:
        for role, route in [('writer', CREATE), ('reader', READ)]:
            actor = case[role]
            if actor['beta']:
                packet = actor['requests'][1 if role == 'writer' else 5]
                events = actor['events']
                observed.append(dict(method=route[0], path=route[1], sdk=actor['sdk'], trace=packet['trace'],
                                     query=packet['query'], events=len(events), response=case['writer']['created']['id'],
                                     revision=revision, source='archived'))
    return observed, dict(receipt=str(receipt.relative_to(evidence)), receipt_sha256=digest(receipt.read_bytes()),
                          wire_sha256=proof['request_evidence_sha256'], revision=revision)


def projection(event):
    view = {k: event[k] for k in ('type', 'sequence_number', 'item_id', 'output_index', 'content_index',
                                  'delta', 'text') if k in event}
    if 'item' in event:
        item = event['item']
        view['item'] = {k: item[k] for k in ('id', 'type', 'role', 'status') if k in item}
    if 'part' in event:
        view['part'] = {k: event['part'][k] for k in ('type', 'text') if k in event['part']}
    if 'response' in event:
        r = event['response']
        view['response'] = {k: r[k] for k in ('id', 'status', 'metadata', 'store', 'model', 'usage')}
        view['response']['messages'] = [[item['id'], [p.get('text') for p in item['content']]]
            for item in r['output'] if item['type'] == 'message']
    return view


def successful(row, sdk_events, sdk, publication):
    raw = base64.b64decode(row['wire'], validate=True)
    values = frames(raw, identified=False)
    require(row['status'] == 200 and row['mime'] == 'text/event-stream' and 2 < len(values) <= 256 and
            [projection(v) for v in values] == [projection(v) for v in sdk_events],
            'SDK Beta events differ from their wire')
    types = [v['type'] for v in values]
    require([v['sequence_number'] for v in values] == list(range(len(values))) and
            types[0] == 'response.created' and types[-1] == 'response.completed' and
            sum(t in ('response.completed','response.incomplete','response.failed','response.cancelled','error')
                for t in types) == 1, 'Beta stream cursor or terminal differs')
    final = values[-1]['response']
    rid = final['id']
    require(re.fullmatch('resp_[0-9a-f]{32}', rid) and final['status'] == 'completed' and
            final['metadata'] == {'sdk': sdk} and final['store'] is True and final['model'] == MODEL and
            all(e['response']['id'] == rid for e in values if 'response' in e), 'Beta response identity differs')
    messages = [item for item in final['output'] if item['type'] == 'message']
    require(len(messages) == 1 and messages[0]['status'] == 'completed' and messages[0]['role'] == 'assistant' and
            len(messages[0]['content']) == 1, 'Beta stream final message differs')
    item = messages[0]
    part = item['content'][0]
    chunks = [e for e in values if e['type'] == 'response.output_text.delta']
    done = [e for e in values if e['type'] == 'response.output_text.done']
    require(part['type'] == 'output_text' and part['text'].strip() == str(publication['publication_revision']) and
            chunks and len(done) == 1 and ''.join(e['delta'] for e in chunks) == done[0]['text'] == part['text'] and
            all(e['item_id'] == item['id'] and e['content_index'] == 0 for e in [*chunks, *done]) and
            final['usage']['input_tokens'] > 0 and final['usage']['output_tokens'] > 0 and
            final['usage']['total_tokens'] == final['usage']['input_tokens'] + final['usage']['output_tokens'],
            'Beta reply does not reconstruct the requested release or usage')
    return rid, [projection(v) for v in values]


def live(actor, publication, expected):
    sdk = actor['sdk']
    require(sdk in expected and CREATE in expected[sdk] and actor['named'] == (sdk not in GENERIC),
            'Beta SDK accessor differs from its installed resource')
    replay = READ in expected[sdk]
    rows = actor['requests']
    require(len(rows) == (3 if replay else 1), 'unexpected Beta request count')
    observed = []
    ident = first = None
    for pos, row in enumerate(rows):
        create = pos == 0
        method, route = CREATE if create else READ
        target = '/v1/responses' if create else '/v1/responses/' + ident
        query = [('beta', 'true')] + ([] if create else [('stream', 'true')])
        require((row['method'], row['path'], row['role'], row['body']) ==
                (method, target, 'peer' if pos == 2 else 'owner', request(sdk, publication) if create else None)
                and sorted(parse_qsl(row['query'], strict_parsing=True, keep_blank_values=True)) == sorted(query)
                and row['lang'] == ('python' if sdk.startswith('python') else 'js') and
                row['version'] == sdk.split('-', 1)[1] and re.fullmatch('req-[0-9a-f]{32}', row['trace']),
                'Beta SDK request, selector or role differs')
        if pos == 2:
            body = json.loads(base64.b64decode(row['wire'], validate=True))
            err = actor['error']
            require(row['status'] == 404 and row['mime'] == 'application/json' and
                    err == dict(kind='NotFoundError', status=404, code=body['error']['code']) and
                    err['code'] == 'object_not_found' and ident not in str(body), 'Beta peer isolation differs')
            continue
        rid, projection_ = successful(row, actor['created' if create else 'replay'], sdk, publication)
        if create:
            ident, first = rid, projection_
        else:
            require((rid, projection_) == (ident, first), 'Beta replay differs from the original complete response')
        observed.append(dict(method=method, path=route, sdk=sdk, trace=row['trace'], query=row['query'],
                             events=len(projection_), response=rid, revision=publication['publication_revision'],
                             source='current'))
    require(replay or (actor['replay'] is None and actor['error'] is None), 'unexpected Beta SDK result')
    return observed


def missing(clients, historic):
    seen = {(e['method'], e['path'], e['sdk']) for e in historic}
    return {sdk: {op for op in (CREATE, READ) if (*op, sdk) not in seen} for sdk in clients
            if any((*op, sdk) not in seen for op in (CREATE, READ))}


def combined(evidence, clients, actors, publication):
    observed, origin = archived(evidence)
    remaining = missing(clients, observed)
    require(set(actors) == set(remaining), 'missing or unexpected Beta SDK device actors')
    traces = {e['trace'] for e in observed}
    ids = {e['response'] for e in observed}
    for sdk, actor in sorted(actors.items()):
        require(sdk == actor['sdk'], 'misattributed Beta SDK result')
        batch = live(actor, publication, remaining)
        rid = batch[0]['response']
        require(rid not in ids, 'Beta response reused across campaigns')
        ids.add(rid)
        for row in actor['requests']:
            require(row['trace'] not in traces, 'Beta HTTP request trace reused')
            traces.add(row['trace'])
        observed.extend(batch)
    counted = {(e['method'], e['path'], e['sdk']) for e in observed}
    require(len(observed) == len(counted) and counted == {(*r, sdk) for r in (CREATE, READ) for sdk in clients},
            'official Beta selectors are missing completed streams')
    return observed, origin


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Extract the stream contract from the pinned official OpenAPI file')
    parser.add_argument('openapi', type=Path)
    print(json.dumps(official_operations(parser.parse_args().openapi.read_bytes()), indent=2))

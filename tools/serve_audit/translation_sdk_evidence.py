"""Index real native audio translations using the actual uploaded form and SDK result."""
from collections import Counter
import hashlib
import json

from .producer_sdk_evidence import capture, require
from .render_sdk_matrix import CATALOG, sha

FORMATS = {'python-2.8.1': None, 'python-2.33.0': 'text', 'python-3.42.1': 'verbose_json',
           'python-3.55.1': 'srt', 'node-6.34.0': 'vtt', 'node-7.47.0': 'json'}
ROUTE = ('POST', '/audio/translations')


def actor_rows(actor, sdk, clip, historical_formats, catalog, contract=None):
    rows = actor['rows']
    require(actor['sdk'] == sdk and len(rows) == 2, 'Unexpected translation client or exchange count')
    fmt = FORMATS[sdk] or 'json'
    counts = Counter()
    for success, row in enumerate(rows):
        form = dict(model='whisper-1' if success else 'missing-q4t-translation-model', file=clip, temperature='0')
        if success and FORMATS[sdk] is not None:
            form['response_format'] = fmt
        require(catalog.match(row, client=sdk) == ROUTE and row['query'] == '' and row['form'] == form,
                'SDK multipart translation, model, format or audio differs')
        require(isinstance(row['trace'], str) and row['trace'].startswith('req-') and
                hashlib.sha256(row['response'].encode()).hexdigest() == row['reply_sha256'],
                'Missing translation request ID or different HTTP body')
        mime = row['content_type'].partition(';')[0]
        if not success:
            body = json.loads(row['response'])
            require(row['status'] == 404 and mime == 'application/json' and 'parsed' not in row and
                    row['error'] == dict(status=404, code='model_not_found') and
                    body['error']['code'] == 'model_not_found' and body['error']['param'] == 'model',
                    'Unconfigured model did not receive its SDK and wire errors')
            method = 'common_error'
        else:
            original = historical_formats[fmt]
            require(row['status'] == original['status'] == 200 and row['content_type'] == original['content_type']
                    and row['response'] == original['wire'] and 'error' not in row,
                    'Measured translation content, subtitle timing or media type differs')
            if fmt in ('json','verbose_json'):
                body = json.loads(row['response'])
                require(mime == 'application/json' and row['parsed'] == body, 'SDK JSON translation differs')
                method = 'request_' + fmt
            else:
                require(row['parsed'] == row['response'], 'SDK text or subtitle translation differs')
                method = fmt
        if contract is not None and mime == 'application/json':
            require(contract.check(row, body, translation_form=form, client=sdk) == (*ROUTE, method),
                    'Translation response differs from its selected OpenAPI contract')
        counts[method] += 1
    return rows, counts


def translation_campaign(evidence, catalog):
    directory = evidence / 'serve-audio-translation-20261124'
    receipt = directory / 'issued-six-sdk-20261130.json'
    proof = json.loads(receipt.read_bytes())
    original = capture(directory/'business.json', proof['original_business_sha256'])
    published = evidence / 'serve-hosted-skill-archives-20261130'
    delivery = capture(published/'delivery.json', proof['release_sha256'])
    capacity = capture(published/'capacity.json', delivery['evidence_sha256']['capacity.json'])
    release = delivery['publication']
    runtime, lease = proof['runtime'], proof['lease']
    require(proof['status'] == runtime['status'] == 'PASS' and release['publication_revision'] == proof['revision']
            and (release['engine'],capacity['ingress'],release['primary']) ==
                (proof['engine'],proof['ingress'],proof['manifest']) and
            proof['official_openapi_sha256'] == json.loads(CATALOG.read_bytes())['official_openapi_sha256'] and
            original['sdk']['wav_sha256'] == proof['audio']['sha256'] and
            proof['audio']['bytes'] == 138284 and runtime['starts'] == 1 and runtime['model_exit'] == 0 and
            runtime['ports_free'] and runtime['unchanged_default'] and proof['protected_files'] == 20 and
            (lease['status'],lease['backend'],lease['returncode'],lease['inherited']) == ('COMPLETED','nvml',0,True)
            and lease['samples'] > 0, 'Translation release, guard, shared source recording or cleanup differs')
    wire = directory / 'issued-six-sdk-wire-20261130.json'
    actors = capture(wire, proof['wire_sha256'])
    require(set(actors) == set(FORMATS) | {'independent-chat'}, 'Incomplete translation client set')
    packets, counts = [], Counter()
    for sdk in FORMATS:
        rows, checked = actor_rows(actors[sdk], sdk, proof['audio'], original['sdk']['formats'], catalog)
        packets.extend((sdk, r) for r in rows)
        counts.update(checked)
    chat = actors['independent-chat']
    row, = chat['requests']
    choice, = row['reply']['choices']
    require(chat['sdk'] == 'python-3.55.1' and catalog.match(row, client=chat['sdk']) == ('POST','/chat/completions')
            and row['status'] == 200 and choice['finish_reason'] == 'stop' and
            choice['message']['content'].strip() == '42', 'Independent post-translation Chat differs')
    packets.append((chat['sdk'],row))
    counts['operation'] += 1
    traced = {r['trace']:r['status'] for _,r in packets}
    expected = {r['trace']: ('model_not_found' if r['status'] == 404 else
                            'translation_completed' if r['path'].endswith('/translations') else 'chat_completed')
                for _,r in packets}
    require(counts == proof['schema_and_formats'] and expected == proof['server_outcomes'] and
            len(traced) == runtime['requests'] == runtime['recorded_requests'] == 13 and
            Counter(traced.values()) == {200:7,404:6}, 'Translation request or response totals differ')
    source = dict(revision=proof['revision'],engine=proof['engine'],ingress=proof['ingress'],
                  manifest=proof['manifest'],requests=len(packets),transport='authenticated native TLS',
                  observed='registered package with native ASR and aligner assets', audio=proof['audio'],
                  requests_by_sdk={sdk:2+int(sdk==chat['sdk']) for sdk in FORMATS},
                  receipt=str(receipt.relative_to(evidence)), receipt_sha256=sha(receipt),
                  wire=str(wire.relative_to(evidence)),wire_sha256=proof['wire_sha256'])
    return 'translation-issued',packets,Counter(str(r['status']) for _,r in packets),source

"""Attribute accepted Skills calls to the SDK, published binary and source archives."""
import base64
from collections import Counter
import io
import json
from zipfile import ZipFile

from .producer_sdk_evidence import capture, require
from .render_sdk_matrix import sha
from .skills_receipt import verify


def archive_inputs(directory, publication):
    encoded = json.loads((directory / 'sdk-archives.json').read_bytes())
    require(set(encoded) == {'primary', 'fallback'}, 'Missing release archive')
    archives = {}
    for role, text in encoded.items():
        data = base64.b64decode(text, validate=True)
        with ZipFile(io.BytesIO(data)) as package:
            require(sorted(package.namelist()) == ['release-check/SKILL.md', 'release-check/release.json'],
                    'Unexpected files in release Skill')
            record = json.loads(package.read('release-check/release.json'))
            require(record == dict(package=publication[role], profile=role,
                                   publication_revision=publication['publication_revision']),
                    'Skill archive describes a different publication')
            manifest = package.read('release-check/SKILL.md').decode()
            require('name: release-check\n' in manifest and 'Read release.json.' in manifest,
                    'Skill package manifest differs')
        archives[role] = data
    return archives


def skills_campaign(directory, clients):
    path = directory / 'issued-six-sdk.json'
    proof = json.loads(path.read_bytes())
    registration = proof['registration']
    guard, run = proof['lease'], proof['runtime']
    require(proof['status'] == registration['status'] == 'PASS' and registration['desired'] == 'STOPPED'
            and registration['publication_revision'] == proof['revision']
            and registration['primary'] == proof['manifest'] and registration['engine'] == proof['engine'],
            'Skills runtime does not match registration')
    require(guard['status'] == 'COMPLETED' and guard['backend'] == 'nvml' and guard['samples'] > 0
            and guard['inherited'] and guard['child_returncode'] == 0 and run['status'] == 'PASS'
            and run['starts'] == 1 and run['model_exit'] == 0 and run['ports_free']
            and run['unchanged_default'] and proof['protected_files'] == 20,
            'Skills qualification requires a completed issued-service run')
    issued_path = directory.parent / 'serve-vector-store-expiration-20261129/delivery.json'
    release = json.loads(issued_path.read_bytes())['publication']
    require(registration == release, 'Skills qualification and issued vector release differ')
    source_path = directory.parent / 'serve-environment-file-pages-20261129/delivery.json'
    source = capture(source_path, proof['source_publication_sha256'])['publication']
    require(sha(directory/'sdk-archives.json') == proof['archives_sha256'], 'Source ZIP digest differs')
    archives = archive_inputs(directory, source)
    wire = directory / 'issued-six-sdk-wire.json'
    records = capture(wire, proof['wire_sha256'])
    require(set(records) == set(clients) | {'independent-chat'}, 'Missing or unexpected Skills actor')
    packets = [(sdk, row) for sdk in clients for row in verify(sdk, records[sdk], archives)]
    require(len({records[sdk]['skill'] for sdk in clients}) == len(clients),
            'Skills creation reused an earlier SDK resource')
    chat = records['independent-chat']
    require(chat['sdk'] == 'python-3.55.1' and chat['mode'] == 'resource'
            and len(chat['requests']) == 1, 'Unexpected independent Chat client')
    row = chat['requests'][0]
    choice = row['reply']['choices'][0]
    require((row['method'], row['path'], row['query'], row['mime'], row['status']) ==
            ('POST', '/v1/chat/completions', '', 'application/json', 200)
            and choice['finish_reason'] == 'stop' and choice['message']['content'].strip() == '42'
            and row['reply']['usage']['completion_tokens'] > 0, 'Independent Chat result differs')
    packets.append((chat['sdk'], row))
    require(len({r['trace'] for _, r in packets}) == len(packets) == run['requests'] == 97,
            'Skills trace uniqueness or number of requests differs')
    statuses = Counter(str(r['status']) for _, r in packets)
    require(statuses == proof['statuses'] == {'200': 79, '404': 18}, 'Skills HTTP results differ')
    source = dict(revision=proof['revision'], manifest=proof['manifest'],
                  transport='native TLS, issued engine and ingress, two private tenants',
                  requests=len(packets), receipt=str(path.relative_to(directory.parent)),
                  receipt_sha256=sha(path), wire=str(wire.relative_to(directory.parent)),
                  wire_sha256=proof['wire_sha256'])
    return 'skills', packets, statuses, source

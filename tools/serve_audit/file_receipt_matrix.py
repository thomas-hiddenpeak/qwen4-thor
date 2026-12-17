"""Add native TLS Files, Uploads and Parts recovery to the creation index."""
import argparse
import csv
import gzip
import io
import json
from pathlib import Path
import re
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.serve_audit import chat_receipt_matrix as chat
from tools.serve_audit.creation_recovery_matrix import (
    EVIDENCE, METHODS, bound_record, require, sdk_index)

STAGE = 'serve-file-recovery-20261217'
DIRECTORY = 'serve-file-recovery-matrix-20261217'
PATHS = {'file': '/v1/files', 'upload': '/v1/uploads', 'part': '/v1/uploads/{upload_id}/parts'}
LOOKUP = 'q4t_replay_only=true'
CONFLICT = 'idempotency_key_conflict'
UNKNOWN = 'stored_write_outcome_unknown'


def inputs(evidence):
    versions = sdk_index(evidence)
    with (evidence / METHODS).open(newline='') as stream:
        methods = {(r['sdk'], '/v1'+r['path']) for r in csv.DictReader(stream)
                   if r['method'] == 'POST' and r['sdk_access'] == 'resource'}
    require(all((sdk, path) in methods for path in PATHS.values() for sdk in versions),
            'SDK lacks a required creation method')
    data = bound_record(evidence, STAGE, 'clients.json.gz')
    binaries = bound_record(evidence, STAGE, 'build.json.gz')
    extra = json.loads(gzip.decompress((evidence / DIRECTORY / 'observations.json.gz').read_bytes()))
    require(extra['binaries'] == {'host': binaries['links']['host']['binary'],
                                  'q4t-ingress': binaries['ingress']['binary']},
            'TLS fixture differs from the qualified candidate')
    return versions, data, extra


def request_path(action, upload):
    return '/receipt' + PATHS[action].format(upload_id=upload)


def check_success(sdk, events, ids, async_fixture):
    require(len(events) == 9, 'Incomplete or extra write attempts')
    for i, (action, identity) in enumerate(zip(PATHS, ids, strict=True)):
        calls = [events[i*2], events[i*2+1], events[i+6]]
        require(re.fullmatch(action + '_[0-9a-f]{32}', identity), 'Wrong resource type')
        require(all(r['key'] == sdk+'-'+action and r['id'] == identity and
                    r['path'] == request_path(action, ids[1]) for r in calls),
                'Key, resource or parent changed on retry')
        require([r['retry'] for r in calls] == ['0', '1', '0'] and
                [r['query'] for r in calls] == ['', '', LOOKUP],
                'Wrong retry count or missing lookup selector')
        if async_fixture:
            require(all(r['status'] == 200 for r in calls), 'Expected a successful async response')
        types = {r['media'] for r in calls}
        if action == 'upload':
            require(types == {'application/json'}, 'Expected JSON for Upload')
        else:
            require(len(types) > 1 and all(re.fullmatch('multipart/form-data; boundary=.+', t) for t in types),
                    'Missing boundary variation')


def check_refusals(sdk, events, upload, async_fixture):
    require(len(events) == 4, 'Unexpected SDK retry after an explicit refusal')
    for i, action in enumerate((*PATHS, 'file')):
        missing = i == 3
        r = events[i]
        require(r['path'] == request_path(action, upload) and r['status'] == 409 and
                r['retry'] == '0' and r['should_retry'] == 'false' and
                r['error'] == (UNKNOWN if missing else CONFLICT),
                'Incorrect conflict, retry header or target')
        if async_fixture:
            require(r['key'] == sdk+('-missing' if missing else '-'+action) and
                    r['query'] == (LOOKUP if missing else ''), 'Wrong refused key or query')


def rows(versions, data, extra):
    """The earlier fixture used a single reserved key for cross-route refusals."""
    primary, refused = data['recovered'], data['refused']
    py = {sdk for sdk in versions if sdk.startswith('python-')}
    require(len(versions) == 6 and len(py) == 4 and
            primary.keys() == refused['checks'].keys() == set(versions) and extra['calls'].keys() == py,
            'Missing or unexpected SDK coverage')
    require(data['starts'] == extra['model_starts'] == refused['model_starts'] == 0 and
            refused['closed'] and extra['closed'], 'Expected closed model-free fixtures')
    require(not refused['parts'] and not refused['listed']['data'] and refused['records'] == 2,
            'A refused request published data')
    seen = set()
    sessions, files, resources = {}, set(), set()
    for sdk, is_extra in [(sdk, False) for sdk in versions] + [(sdk, True) for sdk in sorted(py)]:
        entry = extra['calls'][sdk] if is_extra else primary[sdk]
        require(entry['version'] == sdk.split('-', 1)[1], 'SDK version mismatch')
        ids = entry['ids']
        require(len(ids) == 3 and len(set(ids)) == 3 and not seen.intersection(ids),
                'Duplicate identity across SDK runs')
        seen.update(ids)
        file, upload, part = ids
        if is_extra:
            event_list = entry['events']
            success, errors = event_list[:9], event_list[9:]
            sessions[upload] = {'parts': [part], 'received': 9}
            files.add(file)
            resources.update(ids)
            conflict_parent = upload
        else:
            require(entry['parts'] == [part] and entry['received'] == 9, 'Duplicated part')
            denial = refused['checks'][sdk]
            require(denial['version'] == entry['version'], 'Refusal SDK differs from success SDK')
            success, errors = entry['events'], denial['events']
            conflict_parent = refused['upload']['id']
        check_success(sdk, success, ids, is_extra)
        check_refusals(sdk, errors, conflict_parent, is_extra)
        mode = 'async' if is_extra or sdk.startswith('node-') else 'sync'
        source = DIRECTORY if is_extra else STAGE
        for action, path in PATHS.items():
            media = 'json' if action == 'upload' else 'multipart'

            def row(operation, case, outcome, retry=False):
                return ('POST', path, sdk, 'resource', operation+'_'+mode, media, case,
                        'native_tls_fixture', 2 if retry else 1, '0 1' if retry else '0', outcome, source)

            yield row('automatic_retry', 'stored_key', '200/same_id', retry=True)
            yield row('lookup', 'explicit', '200/same_id')
            case = 'changed_payload' if is_extra or action == 'upload' else 'key_for_other_route'
            yield row('submit', case, '409/'+CONFLICT)
            if action == 'file':
                yield row('lookup', 'missing', '409/'+UNKNOWN)
    require(extra['receipts'] == len(resources) and extra['ids'] == sorted(resources)
            and extra['sessions'] == sessions, 'Unexpected pending Upload, Part or receipt')
    page = extra['listing']
    require(not page['has_more'] and len(page['data']) == len(files) and
            {r['id'] for r in page['data']} == files and all(r['bytes'] == 9 for r in page['data']),
            'Unexpected file listing')


def build(evidence=EVIDENCE):
    previous = chat.build(evidence)
    require(previous.encode() == (evidence / chat.DIRECTORY / 'matrix.csv').read_bytes(),
            'Chat and Responses matrix drift')
    output = io.StringIO()
    output.write(previous)
    csv.writer(output, lineterminator='\n').writerows(rows(*inputs(evidence)))
    return output.getvalue()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    table = build()
    if parser.parse_args().check:
        require((EVIDENCE / DIRECTORY / 'matrix.csv').read_bytes() == table.encode(), 'Stale file recovery matrix')
    else:
        print(table, end='')

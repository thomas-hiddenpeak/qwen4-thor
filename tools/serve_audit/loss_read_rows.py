"""Index the explicit GET after a lost write acknowledgement, once per trace."""
from collections import Counter
import csv
from hashlib import sha256
import json
import re

from tools.serve_audit.creation_recovery_matrix import (
    METHODS, bound_record, fingerprint, require, sdk_index)

TABLE = 'serve-loss-read-index-20261222'
CANCEL = 'serve-cancellation-readback-20261220'
OTHER = 'serve-read-after-loss-20261220'
ROUTES = {
    (CANCEL, 'batch'): '/v1/batches/{batch_id}',
    (CANCEL, 'evals'): '/v1/evals/{eval_id}/runs/{run_id}',
    (CANCEL, 'thread'): '/v1/threads/{thread_id}/runs/{run_id}',
    (CANCEL, 'vector'): '/v1/vector_stores/{vector_store_id}/file_batches/{batch_id}',
    (OTHER, 'vector'): '/v1/vector_stores/{vector_store_id}',
    (OTHER, 'delete'): '/v1/responses/{response_id}?beta=true',
}


def plan(stage, samples):
    """Reduce the versioned fixture to the records required for attribution."""
    result = {}
    for case in samples:
        name = case['name']
        require(name not in result and name.startswith(case['group'] + '/'), 'Duplicate or mislabeled case')
        if stage == CANCEL:
            require(case['beta'] == ('assistants=v2' if case['group'] in ('thread', 'vector') else None),
                    'Unexpected cancellation beta header')
            outcome = case['state']
            if outcome not in ('reject', 'unknown'):
                outcome = dict(id=case['id'], object=case['reply']['object'],
                               status=case['reply']['status'], state=outcome)
        else:
            outcome = case['result']
            if outcome == 'activity':
                outcome = {k: case['reply'][k] for k in ('id', 'status', 'last_active_at', 'expires_at')}
        result[name] = dict(write=case['target'], fault=case['fault'], result=outcome,
                            multi=case.get('multi', False))
    return result


def load(evidence):
    data = {}
    for stage in (CANCEL, OTHER):
        path = evidence/stage
        proof = json.loads((path/'change-validation.json').read_bytes())['artifacts']
        for name in ('cases.py', 'read.py', 'read.mjs', 'checks.csv'):
            require(sha256((path/name).read_bytes()).hexdigest() ==
                    proof[f'docs/evidence/{stage}/{name}'], 'Changed readback driver')
        retained = bound_record(evidence, stage, 'observed.json.gz')
        # A separate Node paging experiment belongs to neither GET route.
        for sdk in ('node-6.34.0', 'node-7.47.0'):
            for key in ('current', 'previous'):
                retained[sdk].pop(key, None)
        fresh = bound_record(evidence, TABLE, stage + '.json.gz')
        require(fingerprint(retained) == fingerprint(fresh), 'Changed post-loss read observations')
        data[stage] = fresh
    return data, bound_record(evidence, TABLE, 'plan.json.gz')


def check_pair(stage, name, case, record):
    group = name.split('/')[0]
    cancel = stage == CANCEL
    delete = group == 'delete'
    method = 'DELETE' if delete else 'POST'
    header = 'assistants=v2' if group in ('thread', 'vector') else None
    require(type(case['multi']) is bool, 'Invalid multi-agent marker')
    if case['multi']:
        require(delete and not cancel, 'Unexpected multi-agent marker')
        header = 'responses_multi_agent=v1'
    target = '/gateway' + case['write']
    suffix = '/cancel' if cancel else '' if delete else '/search'
    require((stage, group) in ROUTES and target.endswith(suffix), 'Unrecognized original write')
    read = target.removesuffix(suffix)
    path = ROUTES[stage, group]
    pattern = re.sub(r'\{\w+\}', '[A-Za-z0-9_-]+', path).replace('?', r'\?')
    require(re.fullmatch('/gateway' + pattern, read), 'Mismatched GET template')
    # Both traces include the exact target, headers and retry count. The
    # delete/search driver also records whether either request had a body.
    expected = [[method, target, '0', header, None], ['GET', read, '0', header, None]]
    if not cancel:
        expected[0].append(None if delete else {'query': 'fixture'})
        expected[1].append(None)
    require(fingerprint(record) == fingerprint([expected, case['result']]),
            'Changed write, GET or outcome after loss')
    status, result = case['fault'], case['result']
    if isinstance(result, dict):
        require(result['id'] == read.rsplit('/', 1)[-1], 'Wrong resource on status read')
        result = result['state'] if cancel else 'activity'
    if status == 'lost':
        require(result == 'unknown', 'Lost GET established a write outcome')
        outcome = 'disconnect'
    else:
        states = (('cancelled', 'other_terminal', 'pending') if cancel else
                  ('visible', 'queued', 'in_progress') if delete else ('activity',))
        require(type(status) is int and
                ((status in (307, 308, 401, 404, 429, 503) and result == 'unknown') or
                 (status in (202, 206) and result == 'reject') or
                 (status == 200 and result in ('reject', *states))),
                'Changed status read classification')
        outcome = str(status) + '/' + result
    return path, outcome


def check_totals(source, stage, counts):
    """Reconcile each SDK and read route with its prior write-side ledger."""
    states = (('cancelled', 'pending', 'other_terminal') if stage == CANCEL else
              ('visible', 'pending', 'activity'))
    expected = Counter()
    for row in csv.DictReader(source):
        sdk, path = row['sdk'], row['get_target']
        delete = path == ROUTES[OTHER, 'delete']
        suffix = '/cancel' if stage == CANCEL else '' if delete else '/search'
        require(row['original_method'] == ('DELETE' if delete else 'POST') and
                row['original_target'] == path + suffix and (sdk, path, 'pairs') not in expected,
                'Duplicate or mismatched write receipt')
        for state in ('pairs', *states, 'reject', 'unknown'):
            expected[sdk, path, state] = int(row[state])
    require(expected == counts, 'Read count or outcome differs from write receipt')


def rows(evidence, data, plans):
    versions = sdk_index(evidence)
    require(set(data) == set(plans) == {CANCEL, OTHER}, 'Missing post-loss stage')
    with (evidence/METHODS).open(newline='') as source:
        access = {(r['sdk'], '/v1'+r['path']): r['sdk_access']
                  for r in csv.DictReader(source) if r['method'] == 'GET'}
    for stage in (CANCEL, OTHER):
        counts = Counter()
        require(data[stage].keys() == set(versions), 'Missing SDK readback')
        require(len(plans[stage]) == (86 if stage == CANCEL else 56), 'Incomplete read plan')
        for sdk in versions:
            report = data[stage][sdk]
            modes = ('sync', 'async_') if sdk.startswith('python-') else ('async_',)
            require(report.keys() == {'version', *modes} and report['version'] == sdk.split('-')[1],
                    'Missing or mismatched read surface')
            for mode in modes:
                series = report[mode]
                require(series.keys() == plans[stage].keys(), 'Missing read after a lost write')
                for name, case in sorted(plans[stage].items()):
                    path, outcome = check_pair(stage, name, case, series[name])
                    state = 'unknown' if outcome == 'disconnect' else outcome.split('/')[1]
                    counts[sdk, path, 'pairs'] += 1
                    counts[sdk, path, 'pending' if state in ('queued', 'in_progress') else state] += 1
                    adapter = 'sdk_get'
                    if stage == CANCEL:
                        action = 'cancel_status'
                    elif name.startswith('delete/'):
                        action = 'delete_visibility'
                        adapter = 'resource' if access[sdk, path] == 'resource' else 'resource_query'
                    else:
                        action = 'search_activity'
                    yield ('GET', path, sdk, adapter, action + ('_sync' if mode == 'sync' else '_async'),
                           'json', name, 'offline_variant', 1, '0', outcome, TABLE)
        with (evidence/stage/'checks.csv').open(newline='') as source:
            check_totals(source, stage, counts)

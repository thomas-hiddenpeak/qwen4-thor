"""Index only final, single-request Responses stream reads and project reopens."""
import csv
from hashlib import sha256
import json

from tools.serve_audit.creation_recovery_matrix import (
    METHODS, ROUTE, bound_record, require, sdk_index)

STREAM = 'serve-response-stream-errors-20261221'
PROJECT = 'serve-project-stream-lookup-20261221'
TABLE = 'serve-response-recovery-join-20261221'
DETAIL = ROUTE + '/{response_id}'
SELECTORS = {'ordinary': '', 'beta': '?beta=true'}
# Public fixture IDs from the native recordings, not IDs from error payloads.
TOOL = 'resp_e037e4f1142292aed7aadcae1be3a085'
FAULT = 'resp_59e30a0d68c303a104f87a339a222c4c'
LIMIT = 'resp_4bbd20a9378cfcb24eceab22936664bb'


def stream_cases():
    """Map the exact fixture names to the expected transport and final decision."""
    base = {}
    for outcome, names in {
        'completed': 'complete resume_complete',
        'failed': 'failed resume_failed',
        'incomplete': 'incomplete',
        'disconnected': 'drop late_drop',
        'stream_error': ('early_error ordinary_error subscriber_error pending_error late_error '
                         'legacy_nested nullable optional resume_error resume_subscriber'),
        'stream_protocol': ('after_done duplicate_diagnostic eof first_malformed flat_untyped '
                            'legacy_projection malformed_code malformed_message malformed_param '
                            'missing_message missing_sequence partial resume_skip resume_stale '
                            'wrong_error_sequence wrong_suffix_sequence'),
    }.items():
        for name in names.split():
            base[name] = ('GET', outcome)
    for name in ('complete duplicate_diagnostic failed first_malformed flat_untyped late_drop '
                 'late_error legacy_nested malformed_code malformed_message ordinary_error').split():
        base['lookup_' + name] = ('POST', base[name][1])
    review = {}
    for name in ('later_mismatch long_id message_bad message_mixed message_valid mixed_progress '
                 'second_bad unnamed_bad unnamed_mixed unnamed_valid wrong_id wrong_metadata '
                 'wrong_object wrong_sequence wrong_status').split():
        for how in ('by_id', 'by_key', 'by_key_known'):
            review[name + '/' + how] = ('GET' if how == 'by_id' else 'POST',
                                        'stream_error' if name.endswith('_valid') else 'stream_protocol')
    late = {name: ('POST', 'stream_protocol' if name == 'invalid' else 'stream_error')
            for name in ('after_progress', 'before_eof', 'invalid', 'no_progress', 'same_known', 'unconfirmed')}
    return {'after': base, 'review-after': review, 'late-after': late}


def inputs(evidence):
    # Counts and headers are assertions in the capturing transports. Bind
    # them too, since neither archive includes raw credentials or headers.
    for stage, scripts in ((STREAM, ('read.py', 'read.mjs', 'cases.py', 'run.py')),
                           (PROJECT, ('probe.py', 'probe.mjs', 'cases.py', 'collect.py'))):
        directory = evidence / stage
        hashes = json.loads((directory / 'change-validation.json').read_bytes())['artifacts']
        for script in scripts:
            require(sha256((directory / script).read_bytes()).hexdigest() ==
                    hashes[f'docs/evidence/{stage}/{script}'], 'Changed recovery capture')
    data = {group: bound_record(evidence, STREAM, group + '.json.gz') for group in stream_cases()}
    data['project'] = bound_record(evidence, PROJECT, 'after.json.gz')
    return data


def check_stream(sdk, name, method, outcome, suffix, record):
    target, info, position, terminal, closed = record
    if method == 'GET':
        rid = {'early_error': FAULT, 'ordinary_error': FAULT, 'resume_error': FAULT,
               'failed': 'resp_failure', 'resume_failed': 'resp_failure',
               'legacy_projection': 'resp_failure', 'incomplete': LIMIT}.get(name, TOOL)
        query = ['stream=true']
        if name.startswith('resume_'):
            query.append('starting_after=1')
        if suffix:
            query.append('beta=true')
        path, _, raw = target.partition('?')
        require(path == DETAIL.format(response_id=rid) and sorted(raw.split('&')) == sorted(query),
                'Changed response ID, selector or suffix')
        last = {'completed': 126, 'failed': 4, 'incomplete': 8}.get(outcome)
        require(terminal is (last is not None), 'Unconfirmed stream terminal')
        if name.endswith('/by_id'):
            case = name.split('/')[0]
            last = (0 if case in ('later_mismatch', 'mixed_progress') else
                    None if case.startswith('wrong_') or case == 'long_id' else 1)
        elif last is None and name not in ('early_error', 'legacy_projection', 'first_malformed'):
            last = 1
        require(position == last and type(position) is type(last), 'Changed stream cursor')
    else:
        require(target == ROUTE + suffix and position is terminal is None, 'Wrong lookup-only route')
    legacy = name.endswith('legacy_nested') or name.partition('/')[0].endswith('_valid')
    remote = 'APIError' if legacy or sdk == 'node-7.47.0' else 'ResponseStreamError'
    expected = {'disconnected': 'lost', 'stream_error': remote,
                'stream_protocol': 'ResponseStreamProtocolError'}.get(outcome, outcome)
    require(info[0] == expected and type(closed) is int and closed == 1,
            'Changed stream outcome or close count')
    if outcome in ('completed', 'failed', 'incomplete'):
        calls = ['call_' + TOOL + '_0'] if outcome == 'completed' else []
        require(info[1] == calls, 'Unexpected tool handoff')


def project_cases():
    result = {f'{cut}/{kind}': ('lookup_remote' if kind in ('unnamed', 'message', 'named', 'typed')
                               else 'lookup_invalid')
              for cut in (0, 5, 9)
              for kind in ('unnamed', 'message', 'named', 'typed', 'missing', 'mixed', 'after_done')}
    result.update({'0/http': 'ConflictError', '0/lost': 'APIConnectionError',
                   '5/subscriber': 'lookup_remote', '9/clean': 'completed'})
    return result


def entries(data, sdk, modes):
    for group, cases in stream_cases().items():
        views = data[group][sdk]
        labels = {name + '/' + selector for name in cases for selector in SELECTORS}
        require(views.keys() == set(modes), 'Missing stream mode')
        for mode in modes:
            require(views[mode].keys() == labels, 'Changed stream sample set')
            for selector, suffix in SELECTORS.items():
                for name, (method, outcome) in cases.items():
                    sample = name + '/' + selector
                    check_stream(sdk, name, method, outcome, suffix, views[mode][sample])
                    action = ('stream_lookup' if method == 'POST' else
                              'stream_suffix' if name.startswith('resume_') else 'stream_read')
                    yield method, suffix, mode, action, 'sse', group + '/' + sample, outcome, STREAM

    # The first two calls are creations. Index only the subsequent read, not
    # the initial failure, the successful control or the local proof check.
    views = data['project'][sdk]
    groups = {(('async' if mode == 'asynchronous' else mode) + '/' + selector): (mode, suffix)
              for mode in modes for selector, suffix in SELECTORS.items()}
    require(views.keys() == groups.keys(), 'Changed project selector or mode')
    cases = project_cases()
    for group, (mode, suffix) in groups.items():
        require(views[group].keys() == cases.keys(), 'Changed project sample set')
        for name, first in cases.items():
            known, final = not name.startswith('0/'), first == 'completed'
            requests = ['call', 'answer'] + ([] if final else ['get' if known else 'lookup'])
            expected = dict(first=first, known=known, final=final, methods=requests, revision=792)
            if mode != 'node':
                expected['reads'] = 1
            observed = views[group][name]
            require(observed == expected and all(type(observed[k]) is type(v) for k, v in expected.items()),
                    'Different lookup, creation, revision or decision')
            if not final:
                method, fmt = ('GET', 'json') if known else ('POST', 'sse')
                action = 'project_get' if known else 'project_lookup'
                yield method, suffix, mode, action, fmt, group + '/' + name + '/' + first, 'verified', PROJECT


def rows(evidence, data):
    versions = sdk_index(evidence)
    require(data.keys() == stream_cases().keys() | {'project'} and
            all(group.keys() == set(versions) for group in data.values()), 'Changed stream SDK set')
    with (evidence / METHODS).open(newline='') as source:
        access = {(r['method'], '/v1' + r['path'], r['sdk']): r['sdk_access'] for r in csv.DictReader(source)}
    for sdk in versions:
        modes = ('node',) if sdk.startswith('node-') else ('sync', 'asynchronous')
        for method, suffix, mode, action, fmt, case, outcome, stage in entries(data, sdk, modes):
            route = (DETAIL if method == 'GET' else ROUTE) + suffix
            resource = access.get((method, route, sdk))
            require(resource == 'resource' or (suffix and resource == 'generic'), 'Missing stream SDK method')
            # These readers use the ordinary SDK resource with an explicit
            # query when the installed version has no named beta resource.
            adapter = 'resource' if resource == 'resource' else 'resource_query'
            op = action + ('_sync' if mode == 'sync' else '_async')
            yield (method, route, sdk, adapter, op, fmt, case, 'offline_variant', 1, '0',
                   '200/' + outcome, stage)

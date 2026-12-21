"""Index recorded recovery contracts by SDK, route, operation and outcome."""
import argparse
import csv
import io
import json
from hashlib import sha256
from pathlib import Path
import re
import sys
import tarfile
from urllib.parse import urlencode

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.serve_audit import beta_delete_rows as beta_delete
from tools.serve_audit import file_receipt_matrix as previous
from tools.serve_audit import loss_read_rows as lost
from tools.serve_audit import recorded_terminal_rows as recorded
from tools.serve_audit import response_recovery_rows as responses
from tools.serve_audit.creation_recovery_matrix import (
    CHAT, COLUMNS, EVIDENCE, METHODS, STAGES, bound_record, fingerprint, require, sdk_index)

DIRECTORY = 'serve-stored-write-matrix-20261218'
WRITES = 'serve-stored-write-client-20261217'
ORIGINAL = 'serve-stored-receipt-recovery-20261216'
GUARD = 'serve-chat-history-guard-20261217'
CREATION = 'serve-chat-creation-history-20261217'
METADATA = 'serve-chat-metadata-readback-20261217'
DETAIL = CHAT + '/{completion_id}'
ROOT = '/v1/conversations'
CONVERSATION = ROOT + '/{conversation_id}'
APPEND = CONVERSATION + '/items'
ITEM = APPEND + '/{item_id}'
CHAT_DELETE = 'serve-chat-delete-retry-20261217'
CONVERSATION_DELETE = 'serve-conversation-delete-retry-20261218'
STALE = 'stored_chat_history_changed'
READS = ['create-a', 'lookup-a', 'create-b', 'detail-b', 'messages-b',
         'create-c', 'detail-c', 'messages-c', 'lookup-c', 'create-d']


def inputs(evidence):
    def load(stage, key):
        return bound_record(evidence, stage, key+'.json.gz')

    return dict(versions=sdk_index(evidence),
                original=load(ORIGINAL, 'observation')['after']['business'],
                writes=load(WRITES, 'results')['clients'],
                guarded=load(METADATA, 'results')['results'],
                guard_requests=load(GUARD, 'requests'), guard_wire=load(GUARD, 'wire'),
                clients=load(CREATION, 'clients')['results'],
                requests=load(CREATION, 'requests'), wire=load(CREATION, 'wire'),
                readers=json.loads((evidence/DIRECTORY/'readers.json').read_bytes()))


def route(path):
    if path == ROOT:
        return ROOT
    if re.fullmatch(CHAT + r'/[a-zA-Z0-9_-]{1,128}', path):
        return DETAIL
    match = re.fullmatch(ROOT + r'/[a-zA-Z0-9_-]{1,128}(/items)?', path)
    require(match, 'Unexpected write target')
    return APPEND if match[1] else CONVERSATION


def recovered_writes(original):
    """Use the SDK fixture names as case labels, never as the consuming SDK."""
    require(original['status'] == 'PASS', 'Missing accepted stored writes')
    cases = {}
    for request in original['requests']:
        name, status = request['name'], request['status']
        if not name.endswith('-lookup') and status != 409:
            continue
        require(request['method'] == 'POST' and name not in cases and
                status in (200, 409) and request['stored'] and
                json.loads(request['body']).get('q4t_replay_only') is True, 'Invalid recorded lookup')
        reply = json.loads(original['wire'][name])
        outcome = 'ok' if status == 200 else reply['error']['code']
        cases[name] = (route(request['path']), outcome, 'offline_sdk', status)
    require(len(cases) == 18, 'Incomplete native fixture set')
    for i in range(3):
        cases[f'query-{i}'] = (APPEND, 'ok', 'offline_variant', 200)
    for error in ('object_reply_memory_exhausted', 'object_commit_unknown', 'object_write_memory_exhausted'):
        cases[error] = (APPEND, error, 'offline_variant', 503)
    cases['disconnect'] = (APPEND, 'disconnect', 'offline_variant', 0)
    for name in ('first_id', 'last_id', 'has_more', 'text', 'count', 'type'):
        cases['page-'+name] = (APPEND, 'protocol', 'offline_variant', 200)
    for action, path in [('create', ROOT), ('conversation', CONVERSATION), ('chat', DETAIL)]:
        for field in ('id', 'object', 'metadata'):
            cases[action+'-'+field] = (path, 'protocol', 'offline_variant', 200)
    return cases


def guarded_writes(requests, wire):
    by_name = {r['name']: r for r in requests}
    require(len(by_name) == len(requests), 'Duplicate metadata request')
    edit, ok, stale = (by_name[key] for key in ('edit-a', 'lookup-a', 'stale-lookup'))
    detail = by_name['detail-a']
    require(all(row['keyed'] and row['method'] == 'POST' and row['tenant'] == detail['tenant']
                for row in (edit, ok, stale)), 'Unbound metadata receipt')
    target = detail['path'] + '?q4t_history_id=' + detail['history'][0]
    require(edit['path'] == target and edit['status'] == 200, 'Wrong original metadata write')
    require(ok['path'] == stale['path'] == target and
            re.fullmatch(CHAT + r'/[a-zA-Z0-9_-]+\?q4t_history_id=[0-9a-f]{32}', target),
            'Changed metadata condition')
    require(ok['status'] == 200 and stale['status'] == 409 and stale['retry'] == ['false']
            and json.loads(wire['stale-lookup.wire'])['error']['code'] == STALE,
            'Expected an explicitly non-retryable stale receipt')
    lookup = dict(json.loads(wire['edit-a.request']), q4t_replay_only=True)
    receipt = json.loads(wire['lookup-a.wire'])
    require(lookup == json.loads(wire['lookup-a.request']) == json.loads(wire['stale-lookup.request'])
            and receipt['metadata'] == lookup['metadata'] and detail['path'] == CHAT + '/' + receipt['id'],
            'Different metadata or missing replay marker')
    return {key: (DETAIL, outcome, source, status) for key, outcome, source, status in (
        ('lookup', 'ok', 'offline_sdk', 200), ('stale', STALE, 'offline_sdk', 409),
        ('lost', 'disconnect', 'offline_variant', 0), ('other-id', 'protocol', 'offline_variant', 200),
        ('other-metadata', 'protocol', 'offline_variant', 200), ('escaped', 'ok', 'offline_variant', 200),
        ('legacy', 'ok', 'offline_variant', 200))}


def write_rows(sdk, mode, observed, cases, stage):
    expected = [[name, values[1], 1] for name, values in cases.items()]
    require(observed == expected, 'Missing, retried or misclassified stored write')
    operation = 'lookup_' + ('sync' if mode == 'sync' else 'async')
    for name, (path, outcome, source, status) in cases.items():
        label = 'disconnect' if not status else f'{status}/{outcome}'
        if stage == METADATA:
            name = 'unconditional_control' if name == 'legacy' else 'history_'+name
        yield ('POST', path, sdk, 'sdk_post', operation, 'json', name, source, 1, '0', label, stage)


def check_history(requests, wire):
    facts = {r['name']: r for r in requests}
    require(len(facts) == len(requests) == 20, 'Ambiguous Thor requests')
    require(all(len(facts['create-'+letter]['history']) == 1 for letter in 'abcd'),
            'Missing or duplicate creation header')
    tags = {letter: facts['create-'+letter]['history'][0] for letter in 'abcd'}
    require(len(set(tags.values())) == 4 and all(re.fullmatch('[0-9a-f]{32}', t) for t in tags.values()),
            'Distinct history tags required')
    require(facts['create-a']['request_digest'] == facts['create-b']['request_digest'] and
            wire['create-a.request'] == wire['create-b.request'], 'Expected identical JSON requests')
    identity = json.loads(wire['create-a.request'])['request_id']
    target = CHAT + '/' + identity
    require(wire['create-a.wire'] == wire['lookup-a.wire'] and
            wire['create-b.wire'] == wire['detail-b.wire'], 'Different JSON receipt')
    stale = facts['stale-first-detail']
    require(stale['method'] == 'GET' and stale['tenant'] == facts['create-a']['tenant'] and
            stale['path'] == target+'?q4t_history_id='+tags['a'] and stale['status'] == 409 and
            stale['retry'] == ['false'] and not stale['history'] and
            json.loads(wire['stale-first-detail.wire'])['error']['code'] == STALE,
            'Missing first-read conflict')
    for name in READS:
        row = facts[name]
        tag = tags[name[-1]]
        post = name.startswith(('create-', 'lookup-'))
        stream = post and name[-1] in 'cd'
        raw = wire[name+'.wire']
        require(row['tenant'] == facts['create-a']['tenant'] and row['bytes'] == len(raw.encode())
                and tag not in raw, 'Wrong tenant, payload length or history header in body')
        require(row['history'] == [tag] and row['status'] == 200 and
                row['media'] == ('text/event-stream' if stream else 'application/json'),
                'Wrong tagged reply')
        path = target + ('/messages' if name.startswith('messages-') else '')
        require((row['method'], row['path']) == (('POST', CHAT) if post else
                ('GET', path+'?q4t_history_id='+tag)), 'Guard dropped from read')
        if post:
            body = json.loads(wire[name+'.request'])
            expected = json.loads(wire['create-'+name[-1]+'.request'])
            if name.startswith('lookup-'):
                expected['q4t_replay_only'] = True
            require(body == expected and body['request_id'] == identity and body['store'] is True and
                    body['stream'] is stream and row['keyed'] == (None if name == 'create-d' else name[-1]),
                    'Chat key or lookup body changed')
        if stream:
            frames = [line[6:] for line in raw.splitlines() if line.startswith('data: ')]
            require(len(frames) > 1 and frames[-1] == '[DONE]' and frames.count('[DONE]') == 1,
                    'Incomplete SSE receipt')
            events = [json.loads(frame) for frame in frames[:-1]]
            detail = json.loads(wire['detail-'+name[-1]+'.wire'])
            require(all(event['id'] == detail['id'] == identity for event in events) and
                    events[-1]['usage'] == detail['usage'] and detail['usage']['completion_tokens'] > 0,
                    'Wrong stream identity or usage')
        elif name.startswith('messages-'):
            messages = [{key: item[key] for key in ('role', 'content')} for item in json.loads(raw)['data']]
            require(messages == json.loads(wire['create-'+name[-1]+'.request'])['messages'],
                    'Different input history')
        else:
            require(json.loads(raw)['id'] == identity, 'Different completion')
    return {name: tags[name[-1]] for name in READS if facts[name]['method'] == 'POST'}


def history_rows(sdk, mode, summary, extra, tags):
    python_async = sdk.startswith('python-') and mode == 'async'
    fields = {'sync', 'async', 'history'} if sdk.startswith('python-') else {'async'}
    require(extra.keys() == fields, 'Unexpected SDK reader set')
    expected = [['stale-first-detail', 409, '0']]
    if python_async:
        expected += [[name, 200, '0'] for name in READS]
        require(extra['history'] == tags, 'AsyncOpenAI history changed')
    else:
        require(summary['calls'] == READS and summary['history'] == tags, 'SDK lost its history binding')
    require(extra[mode] == expected, 'Missing or retried first read')
    yield ('GET', DETAIL, sdk, 'resource', 'retrieve_'+mode, 'json', 'stale_first_detail',
           'offline_sdk', 1, '0', '409/'+STALE, DIRECTORY)
    for name in READS:
        action, key = name.split('-')
        creating = action in ('create', 'lookup')
        path = CHAT if creating else DETAIL + ('/messages' if action == 'messages' else '')
        style = 'sse' if creating and key in 'cd' else 'json'
        # The original reader asserted one call per step but did not record
        # X-Stainless-Retry-Count. An empty cell preserves that distinction.
        yield ('POST' if creating else 'GET', path, sdk, 'resource', action+'_'+mode, style,
               'history_'+name, 'offline_sdk', 1, '0' if python_async else '',
               '200/same_history', DIRECTORY if python_async else CREATION)


def rows(versions, original, writes, guarded, guard_requests, guard_wire, clients, requests, wire, readers):
    require(set(versions) == writes.keys() == readers.keys() == clients.keys()-{'standalone'},
            'SDK set changed')
    original_cases = recovered_writes(original)
    history_cases = guarded_writes(guard_requests, guard_wire)
    tags = check_history(requests, wire)
    for sdk in versions:
        entry = guarded['after-metadata-'+sdk]
        modes = {'sync', 'async'} if sdk.startswith('python-') else {'node'}
        require(entry['sdk'] == sdk and entry['cases'].keys() == writes[sdk].keys() == modes,
                'Unexpected SDK or operation set')
        for method in sorted(modes):
            yield from write_rows(sdk, method, writes[sdk][method], original_cases, WRITES)
            yield from write_rows(sdk, method, entry['cases'][method], history_cases, METADATA)
            mode = 'sync' if method == 'sync' else 'async'
            yield from history_rows(sdk, mode, clients[sdk], readers[sdk], tags)


def build(evidence=EVIDENCE):
    prefix = previous.build(evidence)
    require(prefix.encode() == (evidence/previous.DIRECTORY/'matrix.csv').read_bytes(),
            'Published creation matrix changed')
    stream = io.StringIO()
    stream.write(prefix)
    csv.writer(stream, lineterminator='\n').writerows(rows(**inputs(evidence)))
    return stream.getvalue()


def delete_rows(versions, methods, chat, conversations):
    require(set(versions) == chat.keys() == conversations.keys(), 'Missing delete SDK')
    for sdk in versions:
        lang, version = sdk.split('-')
        modes = ['async', 'sync'] if lang == 'python' else ['async']
        for name, path, stage in [('chat', DETAIL, CHAT_DELETE),
                                  ('conversation', CONVERSATION, CONVERSATION_DELETE),
                                  ('item', ITEM, CONVERSATION_DELETE)]:
            require(methods.get((path, sdk)) == 'resource', 'Missing SDK delete method')
            if name == 'chat':
                entry = chat[sdk]
                labels = {mode: mode if lang == 'python' else 'node' for mode in modes}
                expected = set(labels.values())
            else:
                entry = conversations[sdk]
                labels = {mode: name+'-'+mode for mode in modes}
                expected = {key+'-'+mode for key in ('conversation', 'item') for mode in modes}
            require(entry['version'] == version and entry['reports'].keys() == expected,
                    'Unexpected delete SDK version or mode')
            for mode, label in labels.items():
                trace = entry['reports'][label]
                require(trace == {'lost': ['0', '1'], 'conflict': ['0']},
                        'Unexpected delete retry after interruption or conflict')
                for case in ('lost', 'conflict'):
                    counts = trace[case]
                    yield ('DELETE', path, sdk, 'resource', 'delete_'+mode, 'json', case,
                           'offline_sdk', len(counts), ' '.join(counts),
                           '409/stored_write_outcome_unknown', stage)


def with_deletes(evidence=EVIDENCE):
    # Keep build() reproducible for the earlier, independently verified table.
    prefix = build(evidence)
    require(prefix.encode() == (evidence/DIRECTORY/'matrix.csv').read_bytes(),
            'Published write matrix changed')
    with (evidence/METHODS).open(newline='') as source:
        methods = {('/v1'+r['path'], r['sdk']): r['sdk_access']
                   for r in csv.DictReader(source) if r['method'] == 'DELETE'}
    stream = io.StringIO()
    stream.write(prefix)
    rows = delete_rows(sdk_index(evidence), methods,
                       bound_record(evidence, CHAT_DELETE, 'sdk.json'),
                       bound_record(evidence, CONVERSATION_DELETE, 'sdk.json'))
    csv.writer(stream, lineterminator='\n').writerows(rows)
    return stream.getvalue()


BATCH = 'serve-batch-write-recovery-20261217'
EVAL = 'serve-eval-write-recovery-20261217'
AGENTS = 'serve-agent-session-retry-20261218'
PREWARM = 'serve-environment-sdk-20261130'
COMPLETE_WRITES = 'serve-sdk-write-header-matrix-20261218'
SESSIONS = '/v1/agents/sessions'
SESSION = SESSIONS+'/{session_id}'
EVENTS = SESSION+'/events'
ENVIRONMENTS = '/v1/agents/environments'
EVALS = '/v1/evals'
DEFINITION = EVALS+'/{eval_id}'
RUNS = DEFINITION+'/runs'
UNKNOWN = 'stored_write_outcome_unknown'


def task_rows(versions, batches, evals, requests, wire):
    require(batches['closed'] and batches['model_starts'] == 0 and
            batches['first']['id'] == batches['done']['id'] and
            batches['done']['status'] == 'completed', 'Missing completed Batch')
    require(batches['lookup'].keys() == evals.keys() == set(versions), 'Missing task SDK')
    cases = {'no-receipt': EVALS, 'create-lookup': EVALS, 'foreign-lookup': EVALS,
             'edit-lookup': DEFINITION, 'run-lookup': RUNS, 'run-final': RUNS, 'deleted': RUNS}
    errors = {'no-receipt': UNKNOWN, 'foreign-lookup': UNKNOWN, 'deleted': 'stored_result_unavailable'}
    rows = {r['name']: r for r in requests}
    require(len(rows) == len(requests) and cases.keys() <= rows.keys(), 'Missing Eval operation')
    definition = json.loads(wire['create-lookup.wire'])['id']
    run = json.loads(wire['run-lookup.wire'])['id']
    require(definition.startswith('eval_') and run.startswith('evalrun_'), 'Wrong Eval identifiers')
    for name, path in cases.items():
        row = rows[name]
        owner = 'beta' if name == 'foreign-lookup' else 'alpha'
        require(row['path'] == path.replace('{eval_id}', definition) and row['method'] == 'POST'
                and row['test_key'] and row['tenant'] == owner and
                json.loads(wire[name+'.request']).get('q4t_replay_only') is True,
                'Wrong Eval receipt binding')
        reply = json.loads(wire[name+'.wire'])
        if name in errors:
            require(row['status'] == 409 and row['should_retry'] == 'false' and
                    reply['error']['code'] == errors[name], 'Unexpected Eval error')
        else:
            require(row['status'] == 200 and reply['id'] == (run if path == RUNS else definition),
                    'Unexpected recovered Eval')
    for sdk in versions:
        version = sdk.split('-')[1]
        modes = ['sync', 'async'] if sdk.startswith('python-') else ['async']
        require(batches['lookup'][sdk] == dict(version=version, calls=2, foreign=409,
                                               batch=batches['done']['id']), 'Wrong Batch lookup')
        # Batch probes used the actual resource method on a private CPU TLS
        # server. They counted requests but did not capture the retry header.
        for case, result in [('owner', '200/ok'), ('foreign', '409/'+UNKNOWN)]:
            yield ('POST', '/v1/batches', sdk, 'resource', 'lookup_'+modes[0], 'json',
                   case, 'cpu_tls_sdk', 1, '', result, BATCH)
        records = evals[sdk]
        require(records['version'] == version and records['calls'] == len(modes)*len(cases)
                and records['results'].keys() == cases.keys(), 'Missing Eval SDK lookup')
        for name, path in cases.items():
            expected = errors.get(name, run if path == RUNS else definition)
            require(records['results'][name] == [expected]*len(modes), 'Wrong Eval projection')
            outcome = '409/'+errors[name] if name in errors else '200/ok'
            for mode in modes:
                yield ('POST', path, sdk, 'sdk_post', 'lookup_'+mode, 'json', name,
                       'offline_sdk', 1, '', outcome, EVAL)


def agent_rows(versions, methods, observed, prewarm, session):
    require(observed.keys() == set(versions), 'Missing Agent SDK')
    require(re.fullmatch('agent_session_[A-Za-z0-9_-]{1,114}', session), 'Bad session identity')
    cases = {'create': (SESSIONS, None), 'update': (SESSION, None), 'cancel': (EVENTS, None),
             'unseen': (EVENTS, 'once'), 'tool': (EVENTS, 'once'),
             'prewarm': (ENVIRONMENTS, 'stable-prewarm')}
    for sdk in versions:
        history = prewarm[sdk]
        warms = [r for r in history['requests'] if r['path'] == ENVIRONMENTS and
                 r['role'] == 'owner' and r['status'] == 201 and r['method'] == 'POST']
        require(len(warms) == 1 and warms[0]['reply']['id'] == history['ids']['environment_id']
                and warms[0]['beta'] == 'agents=v1', 'Unverified prewarm fixture')
        result = observed[sdk]
        modes = {'sync', 'async'} if sdk.startswith('python-') else {'async'}
        require(result['version'] == sdk.split('-')[1] and result['reports'].keys() == modes,
                'Missing Agent mode or version')
        for mode in sorted(modes):
            reports = result['reports'][mode]
            require(reports.keys() == cases.keys(), 'Missing Agent case')
            for name, (path, key) in cases.items():
                access = methods.get((path, sdk))
                require(access in ('resource', 'generic') and result['access'] == access == history['mode'],
                        'Wrong SDK method classification')
                entry = reports[name]
                pair = entry['attempts']
                require(len(pair) == 2 and pair[1] == dict(pair[0], count='1') and
                        pair[0]['count'] == '0' and pair[0]['key'] == key and
                        pair[0]['path'] == path.replace('{session_id}', session) and
                        re.fullmatch('[0-9a-f]{64}', pair[0]['body_sha256']),
                        'Changed Agent request or extra retry')
                expected = {'prewarm': '201/'+history['ids']['environment_id'],
                            'tool': '202/accepted'}.get(name, '409/'+UNKNOWN)
                require(entry['outcome'] == expected, 'Wrong Agent retry result')
                # Prewarm supplies a key to a previously recorded success
                # fixture. That variant does not prove server deduplication.
                variant = name == 'prewarm'
                yield ('POST', path, sdk, 'resource' if access == 'resource' else 'sdk_post',
                       'automatic_retry_'+mode, 'empty' if name == 'tool' else 'json', name,
                       'offline_variant' if variant else 'offline_sdk', 2, '0 1',
                       '201/ok' if variant else expected, COMPLETE_WRITES)


def with_applications(evidence=EVIDENCE, *, observed=None):
    from hashlib import sha256
    prefix = with_deletes(evidence)
    require(prefix.encode() == (evidence/CONVERSATION_DELETE/'matrix.csv').read_bytes(),
            'Published delete matrix changed')
    versions = sdk_index(evidence)
    with (evidence/METHODS).open(newline='') as source:
        methods = {('/v1'+r['path'], r['sdk']): r['sdk_access']
                   for r in csv.DictReader(source) if r['method'] == 'POST'}
    stream = io.StringIO()
    stream.write(prefix)
    writer = csv.writer(stream, lineterminator='\n')
    business = bound_record(evidence, EVAL, 'observation.json.gz')['after']['business']
    require(business['status'] == 'PASS', 'Missing Eval acceptance')
    writer.writerows(task_rows(versions, bound_record(evidence, BATCH, 'clients.json.gz'),
                               bound_record(evidence, EVAL, 'recovered.json'), business['requests'],
                               bound_record(evidence, EVAL, 'wire.json.gz')))
    warm = (evidence/PREWARM/'issued-six-sdk-wire.json').read_bytes()
    record = json.loads((evidence/PREWARM/'issued-six-sdk.json').read_bytes())
    require(record['status'] == 'PASS' and sha256(warm).hexdigest() == record['wire_sha256'],
            'Changed environment response')
    if observed is None:
        observed = bound_record(evidence, COMPLETE_WRITES, 'agents.json.gz')
    business = bound_record(evidence, AGENTS, 'observation.json.gz')['after']['business']
    require(business['status'] == 'PASS', 'Missing Agent acceptance')
    writer.writerows(agent_rows(versions, methods, observed, json.loads(warm), business['session']))
    return stream.getvalue()


WORKSPACE = 'serve-agent-workspace-retry-20261218'
ENV_FILES = ENVIRONMENTS+'/{environment_id}/files'
ARTIFACT = SESSION+'/artifacts/{artifact_id}'


def workspace_rows(versions, methods, observed):
    from hashlib import sha256
    from itertools import permutations

    check = observed['control']
    seed = check['seed']
    reports = observed['clients']
    require(set(check['sdks']) == reports.keys() == set(versions), 'Missing workspace SDK')
    cases = {'prewarm': ('POST', ENVIRONMENTS), 'file': ('POST', ENV_FILES),
             'session': ('DELETE', SESSION), 'artifact': ('DELETE', ARTIFACT)}
    ids = dict(session_id=seed['session_id'], environment_id=seed['environment_id'],
               artifact_id=seed['id'])
    require(check['paths'] == {k: path.format(**ids) for k, (_, path) in cases.items()},
            'Workspace target changed')
    # Resource methods may order the same JSON keys differently. Within a
    # retry pair the actual bytes must be identical.
    require(check['bodies'] == dict(prewarm=dict(environment=dict(type='openai_hosted')),
                                    file=dict(type='inline', path='/workspace/change', data='eA==')),
            'Wrong workspace inputs')
    hashes = {}
    for case in cases:
        body = check['bodies'].get(case)
        hashes[case] = {sha256(b'').hexdigest()} if body is None else {
            sha256(json.dumps(dict(items), separators=(',', ':')).encode()).hexdigest()
            for items in permutations(body.items())}
    created = set()
    for sdk in versions:
        lang, version = sdk.split('-')
        client = reports[sdk]
        modes = {'async', 'sync'} if lang == 'python' else {'async'}
        require(client['version'] == version and client['reports'].keys() == modes,
                'Missing workspace mode or version')
        for mode in sorted(modes):
            entries = client['reports'][mode]
            require(entries.keys() == cases.keys(), 'Missing workspace observation')
            for name, (method, path) in cases.items():
                access = methods.get((method, path, sdk))
                require(access in ('generic', 'resource') and access == client['access'],
                        'Wrong workspace SDK method')
                entry = entries[name]
                pair = entry['attempts']
                require(len(pair) == 2 and pair[0]['sha256'] in hashes[name],
                        'Bad SDK attempt count or body')
                warm = name == 'prewarm'
                first = dict(method=method, path=path.format(**ids), count='0',
                             key=sdk+'-'+mode if warm else None, sha256=pair[0]['sha256'])
                if warm:
                    result = entry['result']
                    require(re.fullmatch(r'environment_[a-f0-9]{32}', result)
                            and result not in created and result != ids['environment_id'],
                            'Unbound environment ID')
                    created.add(result)
                    first.update(status=201, stop=[], result=result)
                    second = dict(first, count='1')
                else:
                    second = dict(first, count='1', status=409, stop=['false'], result=UNKNOWN)
                require(pair == [first, second] and entry['result'] == second['result'],
                        'Changed target, receipt, retry header or result')
                yield (method, path, sdk, 'resource' if access == 'resource' else 'sdk_'+method.lower(),
                       'automatic_retry_'+mode, 'json', 'lost_reply' if warm else 'lost_before_dispatch',
                       'cpu_tls_sdk', 2, '0 1', '201/ok' if warm else '409/'+UNKNOWN, WORKSPACE)
    listing, = [r for r in check['checks'] if r['path'] == ENVIRONMENTS+'?limit=50']
    data = json.loads(listing['wire'])
    require(listing['status'] == 200 and not data['has_more'] and
            len(data['data']) == len(created)+1 and
            {r['id'] for r in data['data']} == created | {ids['environment_id']},
            'Workspace was lost or duplicated')


def with_workspaces(evidence=EVIDENCE, *, observed=None):
    prefix = with_applications(evidence)
    require(prefix.encode() == (evidence/COMPLETE_WRITES/'matrix.csv').read_bytes(),
            'Published SDK write-header matrix changed')
    with (evidence/METHODS).open(newline='') as source:
        methods = {(r['method'], '/v1'+r['path'], r['sdk']): r['sdk_access']
                   for r in csv.DictReader(source)}
    if observed is None:
        observed = bound_record(evidence, WORKSPACE, 'tls.json.gz')
    output = io.StringIO()
    output.write(prefix)
    csv.writer(output, lineterminator='\n').writerows(
        workspace_rows(sdk_index(evidence), methods, observed))
    return output.getvalue()


REGISTRIES = 'serve-application-write-guard-20261218'


def registry_rows(versions, routes, probes, clients):
    yield from _guarded_rows(versions, routes, probes, clients, REGISTRIES, 40, 30)


def _guarded_rows(versions, routes, probes, clients, stage, total, posts):
    require(len(routes) == total and set(versions) == clients.keys(), 'Incomplete application coverage')
    require(probes['status'] == 'PASS' and not probes['errors'], 'Incomplete application probe')
    targets = {(r['method'], r['template']) for r in routes}
    require(len(targets) == total and sum(verb == 'POST' for verb, _ in targets) == posts and
            all(verb in ('POST', 'DELETE') and not path.endswith('/cancel')
                for verb, path in targets), 'Unexpected application targets')
    requests = {r['name']: r for r in probes['requests']}
    require(len(requests) == len(probes['requests']), 'Duplicate application observation')
    expected = []
    for index, route in enumerate(routes):
        verb, path = route['method'], route['uri']
        name = 'guard-'+str(index)
        pattern = re.sub(r'\{\w+\}', r'[a-zA-Z0-9_-]+', route['template'])
        require(re.fullmatch(pattern, path) and requests.get(name) == dict(
            name=name, method=verb, path=path, tenant='alpha', count=['1'],
            beta=route['beta'], status=409, retry=['false']), 'Missing rejection or changed target')
        expected.append([verb, path, ['0', '1'], 409, UNKNOWN])
    for sdk in versions:
        entry = clients[sdk]
        lang, version = sdk.split('-')
        modes = {'async', 'sync'} if lang == 'python' else {'async'}
        require(entry['version'] == version and entry['reports'].keys() == modes,
                'Missing application SDK mode or version')
        for mode in sorted(modes):
            require(entry['reports'][mode] == expected, 'Changed SDK attempts or result')
            for verb, path in sorted(targets):
                # All clients used their low-level HTTP methods. A generated
                # resource method can have additional validation and defaults.
                yield (verb, path, sdk, 'sdk_'+verb.lower(), 'automatic_retry_'+mode,
                       'json', 'marked_retry', 'offline_sdk', 2, '0 1', '409/'+UNKNOWN, stage)


def with_registries(evidence=EVIDENCE, *, observed=None):
    prefix = with_workspaces(evidence)
    require(prefix.encode() == (evidence/WORKSPACE/'matrix.csv').read_bytes(),
            'Published workspace matrix changed')
    if observed is None:
        observed = {key: bound_record(evidence, REGISTRIES, filename) for key, filename in (
            ('routes','routes.json'), ('observation','observation.json.gz'), ('clients','clients.json.gz'))}
    stream = io.StringIO()
    stream.write(prefix)
    csv.writer(stream, lineterminator='\n').writerows(
        registry_rows(sdk_index(evidence), observed['routes'],
                      observed['observation']['after']['business'], observed['clients']))
    return stream.getvalue()


RESOURCES = 'serve-sdk-registry-resources-20261218'


def _resource_records(versions, methods, routes, observed, total):
    calls, clients = observed['calls'], observed['clients']
    require(set(versions) == clients.keys(), 'Incomplete resource SDK coverage')
    covered = set()
    for sdk in versions:
        lang, version = sdk.split('-')
        entry = clients[sdk]
        modes = {'sync', 'async'} if lang == 'python' else {'async'}
        require(entry['version'] == version and entry['reports'].keys() == modes,
                'Missing resource SDK mode or version')
        expected = [i for i, r in enumerate(routes)
                    if methods.get((r['method'], r['template'], sdk)) == 'resource']
        covered.update(map(str, expected))
        for mode in sorted(modes):
            results = entry['reports'][mode]
            require([r['index'] for r in results] == expected,
                    'Missing, duplicated or unverified resource call')
            for index, record in zip(expected, results):
                route = routes[index]
                require(str(index) in calls, 'Missing resource arguments')
                name, _, _, fields = calls[str(index)]
                if lang == 'node':
                    name = re.sub(r'_([a-z])', lambda m: m[1].upper(), name)
                attempts = record['attempts']
                require(record == dict(index=index, resource=name, attempts=attempts,
                                       status=409, code=UNKNOWN) and len(attempts) == 2,
                        'Changed resource method, attempt count or rejection')
                yield sdk, mode, route, fields, attempts
    require(covered == calls.keys() and len(covered) == total, 'Changed resource method set')


def resource_rows(versions, methods, routes, observed):
    records = _resource_records(versions, methods, routes, observed, 36)
    for sdk, mode, route, fields, attempts in records:
        body = attempts[0]['body']
        require((json.loads(body) == fields if fields else body == ''),
                'Changed resource payload')
        beta = [route['beta']] if route['beta'] else []
        require(attempts == [dict(method=route['method'], url='https://q4t.invalid'+route['uri'],
                                  count=[n], beta=beta, body=body) for n in ('0', '1')],
                'Changed resource target, beta, retry count or replay body')
        # The native POST probe sent {}. The public methods sent
        # populated objects or no bytes. Both DELETE bodies were empty.
        source = 'offline_variant' if route['method'] == 'POST' else 'offline_sdk'
        yield (route['method'], route['template'], sdk, 'resource', 'automatic_retry_'+mode,
               'json', 'marked_retry', source, 2, '0 1', '409/'+UNKNOWN, RESOURCES)



def with_resources(evidence=EVIDENCE, *, observed=None):
    prefix = with_registries(evidence)
    require(prefix.encode() == (evidence/REGISTRIES/'matrix.csv').read_bytes(),
            'Published application matrix changed')
    with (evidence/METHODS).open(newline='') as source:
        methods = {(r['method'], '/v1'+r['path'], r['sdk']): r['sdk_access']
                   for r in csv.DictReader(source)}
    routes = bound_record(evidence, REGISTRIES, 'routes.json')
    if observed is None:
        observed = bound_record(evidence, RESOURCES, 'resources.json.gz')
    stream = io.StringIO()
    stream.write(prefix)
    csv.writer(stream, lineterminator='\n').writerows(
        resource_rows(sdk_index(evidence), methods, routes, observed))
    return stream.getvalue()


VECTORS = 'serve-vector-write-retry-20261218'


def vector_rows(versions, methods, observed):
    from hashlib import sha256

    require(observed['status'] == 'PASS' and observed['closed'] is True and
            observed['clients'].keys() == set(versions), 'Incomplete vector retry run')
    store, file = observed['store'], observed['file']
    require(re.fullmatch('vs_[a-zA-Z0-9_-]+', store) and re.fullmatch('file_[a-zA-Z0-9_-]+', file),
            'Invalid vector identity')
    root = '/v1/vector_stores'
    detail = root+'/{vector_store_id}'
    items = detail+'/files'
    member = items+'/{file_id}'
    cases = {
        'create': (root, {'name':'first'}),
        'rename': (detail, {'name':'first'}),
        'attach': (items, {'file_id':file, 'attributes':{'stage':'old'}}),
        'change': (member, {'attributes':{'stage':'old'}}),
        'batch': (detail+'/file_batches', {'file_ids':[file]}),
        'detach': (member, None),
        'erase': (detail, None),
    }
    records = {r['name']:r for r in observed['records']}
    require(len(records) == len(observed['records']), 'Duplicate vector state check')
    uri = member.format(vector_store_id=store, file_id=file)
    for name, method, status, count in [('detach', 'DELETE', 200, None),
                                        ('missing', 'GET', 404, None),
                                        ('delayed-delete', 'DELETE', 409, 1),
                                        ('survived', 'GET', 200, None),
                                        ('check-file', 'GET', 200, None),
                                        ('isolated', 'GET', 404, None),
                                        ('remove', 'DELETE', 200, 0),
                                        ('removed', 'GET', 404, None)]:
        r = records.get(name)
        require(r and r['method'] == method and r['path'] == uri and r['count'] == count and
                r['status'] == status and r['other'] == (name == 'isolated'), 'Changed vector state check')
    rejected = records['delayed-delete']
    current = json.loads(records['check-file']['wire'])
    require(rejected['stop'] == ['false'] and json.loads(rejected['wire'])['error']['code'] == UNKNOWN
            and current == json.loads(records['survived']['wire']) and current['id'] == file
            and current['vector_store_id'] == store and current['attributes'] == {'stage':'new'}
            and current['status'] == 'completed', 'Lost or replaced vector membership')
    require(observed['cases'].keys() == cases.keys(), 'Changed vector case set')
    for name, (path, body) in cases.items():
        method = 'DELETE' if body is None else 'POST'
        target = path.format(vector_store_id=store, file_id=file)
        require(observed['cases'][name] == dict(method=method, path=target, body=body),
                'Changed vector attempt arguments')
        digest = sha256(json.dumps(body, separators=(',', ':')).encode() if body else b'').hexdigest()
        attempts = [dict(path=target, method=method, count=n, sha256=digest) for n in ('0', '1')]
        for sdk in versions:
            client = observed['clients'][sdk]
            lang, version = sdk.split('-')
            modes = {'async', 'sync'} if lang == 'python' else {'async'}
            require(client['version'] == version and client['reports'].keys() == modes and
                    methods.get((method, path, sdk)) == 'resource', 'Missing vector SDK method or mode')
            for mode in sorted(modes):
                results = client['reports'][mode]
                require(results.keys() == cases.keys() and results[name] == dict(
                    attempts=attempts, status=409, stop='false', code=UNKNOWN),
                    'Changed vector write or automatic retry outcome')
                yield (method, path, sdk, 'resource', 'automatic_retry_'+mode, 'json',
                       'lost_before_dispatch', 'cpu_tls_sdk', 2, '0 1', '409/'+UNKNOWN, VECTORS)


def with_vectors(evidence=EVIDENCE, *, observed=None):
    prefix = with_resources(evidence)
    require(prefix.encode() == (evidence/RESOURCES/'matrix.csv').read_bytes(),
            'Published SDK resource matrix changed')
    with (evidence/METHODS).open(newline='') as source:
        methods = {(r['method'], '/v1'+r['path'], r['sdk']): r['sdk_access']
                   for r in csv.DictReader(source)}
    if observed is None:
        observed = bound_record(evidence, VECTORS, 'tls.json.gz')
    stream = io.StringIO()
    stream.write(prefix)
    csv.writer(stream, lineterminator='\n').writerows(
        vector_rows(sdk_index(evidence), methods, observed))
    return stream.getvalue()


FILE_RESOURCES = 'serve-file-resource-retry-20261218'
SKILL = '/v1/skills/{skill_id}'
CONTAINER = '/v1/containers/{container_id}'
FILE_WRITES = {
    'skill': '/v1/skills', 'version': SKILL+'/versions', 'default': SKILL,
    'remove_version': SKILL+'/versions/{version}', 'remove_skill': SKILL,
    'container': '/v1/containers', 'copy': CONTAINER+'/files',
    'remove_copy': CONTAINER+'/files/{file_id}', 'remove_container': CONTAINER,
    'remove_file': '/v1/files/{file_id}',
}


def _upload_parts(header, body):
    # MIME boundaries can change on each SDK attempt. Verify the actual part.
    import base64
    from email import policy
    from email.parser import BytesParser

    require(header.startswith('multipart/form-data;') and '\r' not in header and '\n' not in header,
            'Expected an SDK multipart upload')
    message = BytesParser(policy=policy.default).parsebytes(
        b'Content-Type: '+header.encode()+b'\r\n\r\n'+base64.b64decode(body, validate=True))
    parts = list(message.iter_parts())
    require(not message.defects and parts, 'Malformed SDK multipart body')
    return parts


def check_upload(attempt, field, filename, content):
    parts = _upload_parts(attempt['content_type'], attempt['body'])
    require(len(parts)==1, 'Incomplete or extra multipart data')
    part = parts[0]
    require(not part.defects and part.get_content_disposition()=='form-data' and
            part.get_param('name', header='content-disposition') == field and
            part.get_filename()==filename and part.get_payload(decode=True)==content,
            'Changed SDK upload')


def file_resource_rows(versions, methods, observed):
    import base64

    # The original Python 2.33 call omitted the ZIP. Its corrected resource
    # call is isolated in sdk-c, with sdk-b preserved exactly as captured.
    batches = [observed[k] for k in ('sdk-a','sdk-b','sdk-c')]
    require(all(b['closed'] is True for b in batches) and
            [b['status'] for b in batches] == ['PASS','PENDING','PASS'] and
            batches[1]['clients'].get('python-2.33.0', False) is None and
            batches[2]['clients'].keys()=={'python-2.33.0'}, 'Unreconciled skill upload')
    passed = [(sdk, client, b['inputs'][sdk]) for b in batches for sdk, client in b['clients'].items()
              if client is not None]
    require(len(passed)==len(versions) and {s for s,_,_ in passed}==set(versions),
            'Incomplete file SDK coverage')
    for sdk, client, inputs in sorted(passed):
        lang, version = sdk.split('-')
        modes = {'sync','async'} if lang=='python' else {'async'}
        require(client['version']==version and client['reports'].keys()==inputs.keys()==modes,
                'Unexpected file SDK version or mode')
        for mode in sorted(modes):
            data = inputs[mode]
            reports = client['reports'][mode]
            require(reports.keys()==FILE_WRITES.keys(), 'Incomplete file writes')
            require(all(len(r['attempts'])==2 for r in reports.values()), 'Unexpected attempt count')
            first = {key:r['attempts'][0]['reply'] for key,r in reports.items()}
            skill, box, copy = (first[key]['id'] for key in ('skill','container','copy'))
            require(first['skill']['name']==first['version']['name']==first['container']['name']==data['name']
                    and first['skill']['default_version']=='1' and first['version']['skill_id']==skill
                    and first['default']['id']==skill and first['default']['default_version']=='2'
                    and first['default']['latest_version']==first['version']['version']=='2'
                    and first['copy']['container_id']==box and first['copy']['path']=='/mnt/data/release.txt'
                    and first['copy']['bytes']==len(data['text'].encode()), 'File publication mismatch')
            for name, template in FILE_WRITES.items():
                verb = 'DELETE' if name.startswith('remove_') else 'POST'
                target = template.format(skill_id=skill, version='1', container_id=box,
                                         file_id=copy if name=='remove_copy' else data['file'])
                if verb=='DELETE':
                    result = first[name]
                    require(result['deleted'] is True and
                            (result['version']=='1' if name=='remove_version' else
                             result['id']==target.rsplit('/',1)[-1]), 'Different resource deleted')
                access = methods.get((verb, template, sdk))
                generic = sdk=='python-2.8.1' and template.startswith('/v1/skills')
                require(access==('generic' if generic else 'resource'), 'Changed file SDK method')
                report = reports[name]
                initial, retry = report['attempts']
                require(initial['status']==200 and retry['status']==409 and retry['stop']==['false']
                        and retry['reply']['error']['code']==report['code']==UNKNOWN,
                        'Lost file write was repeated or its outcome changed')
                style = 'json'
                for count, attempt in enumerate(report['attempts']):
                    require(attempt['count']==str(count) and attempt['path']==target and
                            attempt['method']==verb, 'Changed file retry target or counter')
                    if verb=='DELETE':
                        require(not attempt['body'], 'Unexpected delete body')
                    elif name=='copy':
                        check_upload(attempt, 'file', 'release.txt', data['text'].encode())
                        style = 'multipart'
                    elif name in ('skill','version') and not generic:
                        archive = data['archives'][int(name=='version')]
                        field = 'files[]' if sdk=='python-2.33.0' else 'files'
                        check_upload(attempt, field, 'records.zip', base64.b64decode(archive, validate=True))
                        style = 'multipart'
                    else:
                        expected = {'skill':{'files':data['archives'][0]},
                                    'version':{'files':data['archives'][1]},
                                    'default':{'default_version':'2'},
                                    'container':{'name':data['name']}}[name]
                        require(json.loads(base64.b64decode(attempt['body'], validate=True))==expected,
                                'Changed JSON file write')
                yield (verb, template, sdk, 'sdk_'+verb.lower() if generic else 'resource',
                       'automatic_retry_'+mode, style, 'lost_reply', 'cpu_tls_sdk', 2, '0 1',
                       '409/'+UNKNOWN, FILE_RESOURCES)


def with_file_resources(evidence=EVIDENCE, *, observed=None):
    prefix = with_vectors(evidence)
    require(prefix.encode() == (evidence/VECTORS/'matrix.csv').read_bytes(),
            'Published vector matrix changed')
    with (evidence/METHODS).open(newline='') as source:
        methods = {(r['method'], '/v1'+r['path'], r['sdk']): r['sdk_access']
                   for r in csv.DictReader(source)}
    if observed is None:
        observed = bound_record(evidence, FILE_RESOURCES, 'tls.json.gz')
    stream = io.StringIO()
    stream.write(prefix)
    csv.writer(stream, lineterminator='\n').writerows(
        file_resource_rows(sdk_index(evidence), methods, observed))
    return stream.getvalue()


SESSION_WRITES = 'serve-session-write-retry-20261218'


def session_rows(versions, observed):
    from hashlib import sha256
    probes = observed['observation']['after']['business']
    routes, wire = observed['routes'], observed['wire']
    for idx, route in enumerate(routes):
        name = 'guard-'+str(idx)
        expected_beta = 'chatkit_beta=v1' if route['template'].startswith('/v1/chatkit/') else None
        require(route['beta'] == expected_beta and
                json.loads(wire[name+'.wire'])['error']['code'] == UNKNOWN and
                wire.get(name+'.request') == ('{}' if route['method'] == 'POST' else None),
                'Changed session guard input or response')
    yield from _guarded_rows(versions, routes, probes, observed['clients'], SESSION_WRITES, 28, 21)

    # Two generated resource methods also ran through the real server. Bind
    # each discarded successful reply to the retry of that very same body.
    requests = {r['name']: r for r in probes['requests']}
    sdk = 'python-3.55.1'
    agent = json.loads(wire['agent.wire'])['id']
    for kind, path, beta, expected in (
            ('session', '/v1/chatkit/sessions', 'chatkit_beta=v1',
             {'user':'retry-test', 'workflow':{'id':agent}}),
            ('secret', '/v1/realtime/client_secrets', None, {'session':{'type':'realtime'}})):
        report = probes['lost'][kind]
        require(report['sdk'] == sdk and sdk in versions and report['issued'] is True and
                report['code'] == UNKNOWN and len(report['attempts']) == 2, 'Incomplete SDK loss probe')
        base = 'lost-'+kind+'-'
        body = wire[base+'0.request']
        require(json.loads(body) == expected and wire[base+'1.request'] == body,
                'Changed session or credential request')
        for count, status in enumerate((200, 409)):
            name = base+str(count)
            require(requests.get(name) == dict(name=name, method='POST', path=path, tenant='alpha',
                    count=[str(count)], beta=beta, status=status, retry=['false'] if count else []) and
                    report['attempts'][count] == dict(sha256=sha256(body.encode()).hexdigest(),
                                                     count=count, status=status),
                    'Changed attempt, owner, path or retry policy')
        issued = json.loads(wire[base+'0.wire'])
        require(json.loads(wire[base+'1.wire'])['error']['code'] == UNKNOWN and
                issued.get('expires_at', 0) > 0 and 'value' not in issued and 'client_secret' not in issued,
                'Missing successful issuance or unsafe receipt')
        if kind == 'session':
            require(issued['id'] == report['session_id'] and issued['status'] == 'active' and
                    issued['workflow']['id'] == agent, 'Lost ChatKit session identity')
        else:
            require(issued['session']['type'] == 'realtime', 'Changed Realtime credential')
        yield ('POST', path, sdk, 'resource', 'automatic_retry_sync', 'json',
               'lost_reply', 'thor_tls', 2, '0 1', '409/'+UNKNOWN, SESSION_WRITES)


def with_sessions(evidence=EVIDENCE, *, observed=None):
    prefix = with_file_resources(evidence)
    require(prefix.encode() == (evidence/FILE_RESOURCES/'matrix.csv').read_bytes(),
            'Published file resource matrix changed')
    if observed is None:
        observed = {key: bound_record(evidence, SESSION_WRITES, filename) for key, filename in (
            ('routes', 'routes.json'), ('observation', 'observation.json.gz'),
            ('wire', 'wire.json.gz'), ('clients', 'clients.json.gz'))}
    stream = io.StringIO()
    stream.write(prefix)
    csv.writer(stream, lineterminator='\n').writerows(session_rows(sdk_index(evidence), observed))
    return stream.getvalue()


BROWSER = 'serve-chatkit-browser-retry-20261218'


def browser_rows(versions, observed):
    import base64

    clients, wire = observed['clients'], observed['wire']
    business = observed['observation']['after']['business']
    require(clients.keys()==set(versions) and business['status']=='PASS' and
            business['sdk_requests']==40 and not business['errors'], 'Incomplete ChatKit run')
    thread = business['answers']['thread']
    require(re.fullmatch('cthr_[a-zA-Z0-9_-]+',thread), 'Invalid ChatKit thread')
    files = set()
    for sdk in versions:
        client = clients[sdk]
        lang, version = sdk.split('-')
        modes = {'sync','async'} if lang=='python' else {'async'}
        require(client['version']==version and client['reports'].keys()==modes,
                'Changed ChatKit SDK or mode')
        for mode, results in sorted(client['reports'].items()):
            label = sdk+'-'+mode
            require(results.keys()=={'title','upload'}, 'Missing ChatKit operation')
            for name, path, style in [('title','/v1/chatkit','json'),
                                      ('upload','/v1/chatkit/attachments','multipart')]:
                report = results[name]
                require(report['code']==UNKNOWN and len(report['attempts'])==2,
                        'Missing or extra browser attempt')
                first, second = report['attempts']
                require(first['status']==200 and second['status']==409 and second['stop']==['false']
                        and second['reply']['error']['code']==UNKNOWN, 'Browser write was repeated')
                for index, request in enumerate(report['attempts']):
                    require(request['count']==str(index) and request['method']=='POST' and
                            request['path']==path, 'Changed browser target or retry count')
                    if name=='upload':
                        check_upload(request, 'file', 'release.txt', label.encode())
                    else:
                        require(json.loads(base64.b64decode(request['body'], validate=True))==
                                dict(type='threads.update', params=dict(thread_id=thread,title=label)),
                                'Changed thread or title')
                reply = first['reply']
                if name=='upload':
                    require(re.fullmatch('file_[a-zA-Z0-9_-]+',reply['id']) and
                            reply['id'] not in files and reply['name']=='release.txt',
                            'Missing or duplicated attachment')
                    files.add(reply['id'])
                else:
                    require(reply['id']==thread and reply['title']==label, 'Missing title update')
                yield ('POST', path, sdk, 'sdk_post', 'automatic_retry_'+mode, style,
                       'lost_reply', 'thor_tls', 2, '0 1', '409/'+UNKNOWN, BROWSER)
    final = json.loads(wire['current.wire'])
    require(len(files)==10 and final['id']==thread and final['title']=='python-3.55.1-async' and
            [r['id'] for r in json.loads(wire['listing.wire'])['data']]==[thread],
            'Missing attachment, overwritten title or duplicate thread')


def with_browser(evidence=EVIDENCE, *, observed=None):
    prefix = with_sessions(evidence)
    require(prefix.encode() == (evidence/SESSION_WRITES/'matrix.csv').read_bytes(),
            'Published session matrix changed')
    if observed is None:
        observed = {key: bound_record(evidence, BROWSER, key+'.json.gz')
                    for key in ('observation', 'wire', 'clients')}
    stream = io.StringIO()
    stream.write(prefix)
    csv.writer(stream, lineterminator='\n').writerows(browser_rows(sdk_index(evidence), observed))
    return stream.getvalue()


SESSION_RESOURCES = 'serve-sdk-session-resources-20261218'


def _session_upload(fields, media, body):
    require(len(media) == 1, 'Missing or duplicate multipart type')
    parts = _upload_parts(media[0], body)
    pending = dict(fields)
    for part in parts:
        field = part.get_param('name', header='content-disposition')
        require(not part.defects and part.get_content_disposition() == 'form-data'
                and field in pending, 'Invalid or repeated session field')
        value = pending.pop(field)
        if isinstance(value, dict):
            filename, mime = value['fixture_file']
            require(part.get_filename() == filename and part.get_content_type() == mime
                    and part.get_payload(decode=True) == b'q4t fixture',
                    'Changed synthetic media part')
        else:
            require(part.get_filename() is None and part.get_payload(decode=True) == value.encode(),
                    'Changed multipart argument')
    require(not pending, 'Missing multipart field')


def _session_format(route, fields, sdk, attempts):
    import base64

    path = route['template']
    beta = [route['beta']] if route['beta'] else []
    # Both SDK families attach this legacy beta to just these two routes.
    if path in ('/v1/realtime/transcription_sessions', '/v1/realtime/sessions'):
        beta = ['assistants=v2']
    multipart = any(isinstance(v, dict) and 'fixture_file' in v for v in fields.values())
    for n, attempt in enumerate(attempts):
        media, body = attempt['media'], attempt['body']
        require(attempt == dict(method=route['method'], url='https://q4t.invalid'+route['uri'],
                                count=[str(n)], beta=beta, body=body, media=media),
                'Changed resource target, beta or retry count')
        if multipart:
            _session_upload(fields, media, body)
            style = 'multipart'
            continue
        require(body == attempts[0]['body'], 'Changed session replay body')
        raw = base64.b64decode(body, validate=True)
        if route['method'] == 'DELETE' or path.endswith('/hangup'):
            require(not raw and not fields and
                    media == ([] if sdk.startswith('node-') else ['application/json']),
                    'Unexpected payload on a zero-byte method')
            style = 'empty'
        elif path == '/v1/realtime/calls':
            require(media == ['application/sdp'] and raw == fields['sdp'].encode(),
                    'Changed Realtime SDP')
            style = 'sdp'
        else:
            require(media == ['application/json'] and
                    raw == json.dumps(fields, separators=(',', ':')).encode(),
                    'Changed session JSON')
            style = 'json'
    # Match the captured POST probe only for literal {}, including beta.
    same = (style == 'empty' and route['method'] == 'DELETE') or (
        style == 'json' and raw == b'{}' and not beta)
    return style, 'offline_sdk' if same else 'offline_variant'


def session_resource_rows(versions, methods, routes, observed):
    records = _resource_records(versions, methods, routes, observed, 26)
    for sdk, mode, route, fields, attempts in records:
        style, source = _session_format(route, fields, sdk, attempts)
        yield (route['method'], route['template'], sdk, 'resource', 'automatic_retry_'+mode,
               style, 'marked_retry', source, 2, '0 1', '409/'+UNKNOWN, SESSION_RESOURCES)


def receipt_cases(evidence=EVIDENCE):
    """Use the exact URI, key, JSON and result of each earlier receipt lookup."""
    def business(stage):
        data = bound_record(evidence, stage, 'observation.json.gz')['after']['business']
        require(data['status'] == 'PASS', 'Unqualified receipt inputs')
        return data

    stored, evals = business(ORIGINAL), business(EVAL)
    wire = bound_record(evidence, EVAL, 'wire.json.gz')
    targets = {
        DETAIL: 'chat.completions.update', ROOT: 'conversations.create',
        CONVERSATION: 'conversations.update', APPEND: 'conversations.items.create',
        EVALS: 'evals.create', DEFINITION: 'evals.update', RUNS: 'evals.runs.create',
    }
    keys = ('id', 'object', 'eval_id', 'metadata', 'name', 'status', 'first_id', 'last_id', 'has_more')
    rows = []
    for group in (stored, evals):
        for req in group['requests']:
            name = req['name']
            if group is stored:
                if not (name.endswith('-lookup') or req['status'] == 409):
                    continue
                body, key, reply = req['body'], req['stored'], stored['wire'][name]
                stop = req['headers'].get('x-should-retry')
            else:
                if name not in ('no-receipt', 'create-lookup', 'foreign-lookup', 'edit-lookup',
                                'run-lookup', 'run-final', 'deleted'):
                    continue
                body, key, reply = wire[name+'.request'], req['test_key'], wire[name+'.wire']
                stop = req['should_retry']
            path, status = req['path'], req['status']
            payload, result = json.loads(body), json.loads(reply)
            require(key and req['method'] == 'POST' and payload.get('q4t_replay_only') is True and
                    (status == 200 or (status == 409 and stop == 'false')), 'Unsafe lookup fixture')
            for template, method in targets.items():
                match = re.fullmatch(re.sub(r'\{\w+\}', r'([a-zA-Z0-9_-]+)', template), path)
                if match:
                    rows.append(dict(case=name, path=path, template=template, resource=method,
                                     args=list(match.groups()), key=key, body=payload, reply=reply,
                                     status=status, fields=[k for k in keys if k in result]))
                    break
            else:
                raise ValueError('Unexpected receipt path')
    require(len({r['case'] for r in rows}) == len(rows) == 25 and
            {r['template'] for r in rows} == targets.keys(), 'Incomplete SDK receipt cases')
    return rows


def receipt_resource_rows(versions, methods, cases, clients):
    require(clients.keys() == set(versions), 'Missing receipt SDK')
    for sdk in versions:
        entry = clients[sdk]
        modes = {'sync', 'async'} if sdk.startswith('python-') else {'async'}
        require(entry['version'] == sdk.split('-')[1] and entry['reports'].keys() == modes,
                'Wrong SDK version or receipt modes')
        for mode in sorted(modes):
            reports = entry['reports'][mode]
            require(len(reports) == len(cases), 'Missing or extra receipt call')
            for row, report in zip(cases, reports):
                path = row['template']
                require(methods.get(('POST', path, sdk)) == 'resource', 'Missing SDK receipt method')
                attempt = dict(method='POST', url='https://q4t.invalid'+row['path'], body=row['body'],
                               key=[row['key']], count=['0'], beta=[], media=['application/json'])
                expected = dict(case=row['case'], resource=row['resource'], attempts=[attempt])
                result = json.loads(row['reply'])
                if row['status'] == 409:
                    expected.update(status=409, code=result['error']['code'])
                    outcome = '409/'+expected['code']
                else:
                    expected['identity'] = {k: result[k] for k in row['fields']}
                    if 'first_id' in row['fields']:
                        expected['items'] = [item['id'] for item in result['data']]
                    outcome = '200/ok'
                require(report == expected and report['attempts'][0]['body'].get('q4t_replay_only')
                        is True, 'Changed receipt identity, request, outcome or attempt count')
                yield ('POST', path, sdk, 'resource', 'lookup_'+mode, 'json', row['case'],
                       'offline_sdk', 1, '0', outcome, SESSION_RESOURCES)


def with_session_resources(evidence=EVIDENCE, *, observed=None, lookups=None):
    prefix = with_browser(evidence)
    require(prefix.encode() == (evidence/BROWSER/'matrix.csv').read_bytes(),
            'Published ChatKit matrix changed')
    with (evidence/METHODS).open(newline='') as source:
        methods = {(r['method'], '/v1'+r['path'], r['sdk']): r['sdk_access']
                   for r in csv.DictReader(source)}
    routes = bound_record(evidence, SESSION_WRITES, 'routes.json')
    if observed is None:
        observed = bound_record(evidence, SESSION_RESOURCES, 'resources.json.gz')
    if lookups is None:
        lookups = bound_record(evidence, SESSION_RESOURCES, 'lookups.json.gz')
    stream = io.StringIO()
    stream.write(prefix)
    writer = csv.writer(stream, lineterminator='\n')
    versions = sdk_index(evidence)
    writer.writerows(session_resource_rows(versions, methods, routes, observed))
    writer.writerows(receipt_resource_rows(versions, methods, receipt_cases(evidence), lookups))
    return stream.getvalue()


BATCH_RECEIPTS = 'serve-sdk-batch-receipts-20261218'


def batch_lookup_rows(versions, clients, wire):
    """Only index native replies. Historical GETs and controls are separate."""
    original = json.loads(wire['create.request'])
    expected = dict(original, q4t_replay_only=True)
    initial = json.loads(wire['lookup.wire'])
    final = json.loads(wire['final.wire'])
    require(initial['id'] == final['id'] and initial['status'] == 'validating'
            and final['status'] == 'completed' and
            all(view[k] == v for view in (initial, final) for k, v in original.items()),
            'Batch identity or status changed')
    cases = [('lookup', 'accept', None), ('final', 'accept', None), ('foreign-lookup', '409', UNKNOWN)]
    require(all(json.loads(wire[name+'.request']) == expected for name, _, _ in cases) and
            json.loads(wire['foreign-lookup.wire'])['error']['code'] == UNKNOWN,
            'Batch lookup fixture changed')
    require(set(versions) == clients.keys(), 'Missing Batch lookup SDK')
    for sdk in versions:
        client = clients[sdk]
        modes = ('async_',) if sdk.startswith('node-') else ('sync', 'async_')
        require(client.keys() == set(modes) | {'version'} and client['version'] == sdk.partition('-')[2],
                'Wrong SDK or execution mode')
        for mode in modes:
            observed = [r for r in client[mode] if r[0].startswith('wire/')]
            require(observed == [['wire/'+name, verdict, 1, '0', error] for name, verdict, error in cases],
                    'Batch lookup coverage, outcome or retry count changed')
            for name, _, attempts, count, error in observed:
                yield ('POST', '/v1/batches', sdk, 'sdk_post', 'lookup_'+mode.rstrip('_'), 'json',
                       name.split('/')[1], 'offline_sdk', attempts, count,
                       '409/'+error if error else '200/ok', BATCH_RECEIPTS)


def with_batch_receipts(evidence=EVIDENCE, *, clients=None):
    prefix = with_session_resources(evidence)
    require(prefix.encode() == (evidence/SESSION_RESOURCES/'matrix.csv').read_bytes(),
            'Published SDK resource matrix changed')
    if clients is None:
        clients = bound_record(evidence, BATCH_RECEIPTS, 'results.json.gz')['new']
    wire = bound_record(evidence, BATCH, 'wire.json.gz')
    stream = io.StringIO()
    stream.write(prefix)
    writer = csv.writer(stream, lineterminator='\n')
    writer.writerows(batch_lookup_rows(sdk_index(evidence), clients, wire))
    return stream.getvalue()


BETA_RECOVERY = 'serve-sdk-beta-recovery-20261219'
BETA_SUFFIX = '?beta=true'


def _beta_inputs(evidence):
    # Derive expected IDs and original bodies independently of the SDK traces.
    wire = bound_record(evidence, STAGES['keyed'], 'observation.json.gz')['after']['business']
    require(wire['status'] == 'PASS', 'Missing original Response wire data')
    requests = {r['name']: r for r in wire['requests']}
    original = {kind: json.loads(requests[kind+'-0']['body']) for kind in ('background', 'sse')}
    stage = evidence/'serve-responses-sdk-business-20261128'
    raw = (stage/'requests.json').read_bytes()
    require(sha256(raw).hexdigest() == json.loads((stage/'business.json').read_bytes())[
        'request_evidence_sha256'], 'Changed beta paging evidence')
    page = next(c['reader'] for c in json.loads(raw) if c['reader']['beta'])
    rid = page['requests'][2]['path'].split('/')[3]
    cursor = page['pages'][0]['id']
    require(page['pages'][0]['more'] and not page['pages'][1]['more']
            and 'after='+cursor in page['requests'][3]['query'], 'Changed page cursor')
    return original, wire['ids'], rid, cursor


def _beta_cases():
    for action in ('recover', 'stream', 'retrieve', 'project', 'cancel'):
        for suffix in ('', '-multi', '-regular', '-redirect'):
            yield action+suffix, action, '307' if suffix == '-redirect' else 'completed'
    yield 'unconfirmed', 'recover', '409/'+UNKNOWN
    yield 'not-found', 'retrieve', '404/object_not_found'
    yield 'rate', 'recover', '429'
    yield 'cancel-lost', 'cancel', 'disconnect'
    for action in ('items', 'next'):
        yield action, action, 'page'
    for action in ('create', 'direct-cancel', 'compact', 'count', 'delete'):
        yield action, action, 'disconnect' if action in ('create', 'delete') else '503'
    for suffix in ('', '-zero', '-project', '-regular', '-multi'):
        yield 'resume'+suffix, 'resume', 'completed'
    yield 'resume-redirect', 'resume', '307'
    yield 'resume-lost', 'resume', 'disconnect'
    yield 'resume-not-found', 'resume', '404/object_not_found'
    for suffix in ('-gap', '-truncated', '-foreign'):
        yield 'resume'+suffix, 'resume', 'rejected'


def _beta_attempt(name, action, attempt, inputs):
    original, ids, page_id, cursor = inputs
    rid = ids['sse' if action == 'resume' else 'background']
    method, target, count, header, key, body = attempt
    marked = action in ('recover', 'stream')
    beta = not name.endswith('-regular')
    multi = 'responses_multi_agent=v1' if name.endswith('-multi') else None
    expected_key = 'original' if marked or action == 'create' else None
    require((count, header, key) == ('0', multi, expected_key), 'Wrong retry count, beta header or key')
    expected_method = 'POST'
    expected_body = None
    route = '/v1/responses'
    query = [('beta', 'true')] if beta else []
    if marked:
        expected_body = dict(original['sse' if action == 'stream' else 'background'], q4t_replay_only=True)
        operation = 'lookup'
    elif action == 'create':
        expected_body = original['background']
        operation = 'single_write'
    elif action in ('compact', 'count'):
        route += '/compact' if action == 'compact' else '/input_tokens'
        expected_body = dict(model=original['background']['model'], input=[dict(role='user', content='42')])
        operation = 'single_write'
    else:
        route += '/{response_id}'
        if action in ('cancel', 'direct-cancel'):
            route += '/cancel'
            operation = 'single_write' if action == 'direct-cancel' else 'cancel'
        elif action == 'delete':
            expected_method, operation = 'DELETE', 'single_write'
        else:
            expected_method, operation = 'GET', 'retrieve'
            if action == 'resume':
                operation = 'resume'
                query.append(('stream', 'true'))
                if name != 'resume':
                    query.append(('starting_after', '0' if name == 'resume-zero' else '1'))
            if action == 'project' or name == 'resume-project':
                query += [('include[]', 'file_search_call.results'), ('include[]', 'web_search_call.results')]
            elif action in ('items', 'next'):
                operation = 'page'
                route += '/input_items'
                rid = page_id
                query += [('limit', '1'), ('order', 'asc')]
                if action == 'next':
                    query.append(('after', cursor))
    path, sep, raw = target.partition('?')
    require(method == expected_method and path == '/gateway'+route.format(response_id=rid)
            and bool(sep) == bool(query) and sorted(raw.split('&') if sep else []) ==
            sorted(urlencode([kv]) for kv in query), 'Changed beta method, target or query')
    require(fingerprint(body) == fingerprint(expected_body), 'Changed Response body or lookup marker')
    return route+(BETA_SUFFIX if beta else ''), operation


def beta_rows(evidence, clients):
    versions = sdk_index(evidence)
    require(set(versions) == clients.keys(), 'Missing beta SDK')
    inputs = _beta_inputs(evidence)
    with (evidence/METHODS).open(newline='') as source:
        resources = {(r['sdk'], r['method'], '/v1'+r['path']): r['sdk_access']
                     for r in csv.DictReader(source) if r['path'].startswith('/responses')}
    cases = list(_beta_cases())
    for sdk in versions:
        node = sdk.startswith('node-')
        modes = ('async_',) if node else ('sync', 'async_')
        client = clients[sdk]
        require(client.keys() == set(modes) | {'version'} and client['version'] == sdk.partition('-')[2],
                'Wrong beta SDK or execution mode')
        for mode in modes:
            require(len(client[mode]) == len(cases), 'Incomplete beta controls')
            for row, (name, action, expected) in zip(client[mode], cases):
                case, access, outcome, attempts = row
                if node and expected == '307':
                    expected = 'redirect_error'
                require(case == name and outcome == expected and len(attempts) == 1,
                        'Changed beta case, outcome or attempts')
                path, operation = _beta_attempt(name, action, attempts[0], inputs)
                method = attempts[0][0]
                sdk_access = resources.get((sdk, method, path))
                generic = 'sdk_'+method.lower() if operation in ('page', 'single_write') else 'resource_query'
                require(sdk_access in ('generic', 'resource') and
                        access == ('resource' if sdk_access == 'resource' else generic), 'Wrong beta accessor')
                result = {'completed': '200/completed', 'page': '200/page'}.get(outcome, outcome)
                yield (method, path, sdk, access, operation+'_'+mode.rstrip('_'),
                       'sse' if action in ('stream', 'resume') else 'json', name, 'offline_variant',
                       len(attempts), attempts[0][2], result, BETA_RECOVERY)


def _single_posts():
    text = dict(input='42', model='q4t')
    return {
        'speech': ('/audio/speech', dict(text, voice='alloy')),
        'transcriptions': ('/audio/transcriptions', 'multipart'),
        'translations': ('/audio/translations', 'multipart'),
        'batch': ('/batches/{batch_id}/cancel', None),
        'chatkit': ('/chatkit/sessions/{session_id}/cancel', None),
        'completions': ('/completions', dict(prompt='42', model='q4t')),
        'decisions': ('/decisions', dict(text, questions=[
            dict(type='predicate', name='check', instructions='True?')])),
        'embeddings': ('/embeddings', dict(text, encoding_format='base64')),
        'evals': ('/evals/{eval_id}/runs/{run_id}/cancel', None),
        'moderations': ('/moderations', text),
        'compact': ('/responses/compact', text),
        'count': ('/responses/input_tokens', text),
        'thread': ('/threads/{thread_id}/runs/{run_id}/cancel', None),
        'cancel': ('/uploads/{upload_id}/cancel', None),
        'complete': ('/uploads/{upload_id}/complete', dict(part_ids=['part_a'])),
        'vector': ('/vector_stores/{vector_store_id}/file_batches/{batch_id}/cancel', None),
        'search': ('/vector_stores/{vector_store_id}/search', dict(query='42')),
    }


def single_post_rows(evidence, clients):
    """These are sender controls only. They do not establish server-side recovery."""
    versions = sdk_index(evidence)
    require(set(versions) == clients.keys(), 'Missing single POST SDK')
    ids = dict(batch_id='batch_a', eval_id='eval_a', run_id='run_a', session_id='session_a',
               thread_id='thread_a', upload_id='upload_a', vector_store_id='vs_a')
    with (evidence/METHODS).open(newline='') as source:
        resources = {(r['sdk'], r['path']): r['sdk_access'] for r in csv.DictReader(source)
                     if r['method'] == 'POST'}
    cases = [(action, path, payload, fault) for action, (path, payload) in _single_posts().items()
             for fault in (307, 503, 'lost')]
    for sdk in versions:
        node = sdk.startswith('node-')
        modes = ('async_',) if node else ('sync', 'async_')
        client = clients[sdk]
        require(client.keys() == set(modes) | {'version'} and client['version'] == sdk.partition('-')[2],
                'Wrong single POST SDK or execution mode')
        for mode in modes:
            require(len(client[mode]) == len(cases), 'Missing single POST control')
            for observed, (action, path, payload, fault) in zip(client[mode], cases):
                name, access, case, outcome, attempts = observed
                # Legacy evals.runs.cancel omits /cancel. Use a generic POST
                # for the canonical path instead of attributing an alias to it.
                entry = 'resource' if resources[sdk, path] == 'resource' else 'sdk_post'
                expected = {307: 'redirect_error' if node else '307', 503: '503', 'lost': 'disconnect'}
                require([name, access, case, outcome] == [action, entry, fault, expected[fault]],
                        'Wrong POST fault or SDK accessor')
                beta = ('assistants=v2' if action in ('thread', 'vector', 'search') else
                        'chatkit_beta=v1' if action == 'chatkit' else None)
                wire = ['POST', '/gateway/v1'+path.format(**ids), '0', beta, None, payload]
                require(fingerprint(attempts) == fingerprint([wire]), 'Changed single POST attempt')
                style = 'multipart' if payload == 'multipart' else 'empty' if payload is None else 'json'
                yield ('POST', '/v1'+path, sdk, entry, 'single_write_'+mode.rstrip('_'),
                       style, action+'-'+str(fault), 'offline_variant', 1, '0', outcome, BETA_RECOVERY)


def with_beta_recovery(evidence=EVIDENCE, *, clients=None, posts=None):
    prefix = with_batch_receipts(evidence)
    require(prefix.encode() == (evidence/BATCH_RECEIPTS/'matrix.csv').read_bytes(),
            'Published Batch recovery matrix changed')
    if clients is None or posts is None:
        data = bound_record(evidence, BETA_RECOVERY, 'results.json.gz')
        if clients is None:
            clients = data['new']
        if posts is None:
            posts = data['post']
    stream = io.StringIO()
    stream.write(prefix)
    writer = csv.writer(stream, lineterminator='\n')
    writer.writerows(beta_rows(evidence, clients))
    writer.writerows(single_post_rows(evidence, posts))
    return stream.getvalue()


INPUT_PAGES = 'serve-input-item-recovery-20261220'
INPUT_ROUTE = '/v1/responses/{response_id}/input_items'
_PAGE_ERRORS = {'307': 'redirect', '400': 'invalid_request', '401': 'unauthorized',
                '403': 'forbidden', '404': 'object_not_found', '429': 'rate_limit_exceeded',
                '503': 'response_read_memory_exhausted'}


def _input_pages(evidence):
    # The business records store the observed role, text, ID and continuation
    # flag. Derive the expected public envelope independently of the SDK run.
    stage = evidence/'serve-responses-sdk-business-20261128'
    raw = (stage/'requests.json').read_bytes()
    require(sha256(raw).hexdigest() == json.loads((stage/'business.json').read_bytes())[
        'request_evidence_sha256'], 'Changed input page origin')
    records = json.loads(raw)
    for beta in (False, True):
        reader = next(c['reader'] for c in records if c['reader']['beta'] is beta)
        first, second = reader['pages']
        start, following = reader['requests'][2:4]
        rid = start['path'].split('/')[3]
        require(start['path'] == following['path'] == INPUT_ROUTE.format(response_id=rid)
                and first['more'] and not second['more'] and first['id'] != second['id']
                and 'after='+first['id'] in following['query'], 'Changed input page progression')
        yield beta, rid, first, second


def _input_expected(case, first, second):
    if case in _PAGE_ERRORS:
        return [int(case), _PAGE_ERRORS[case]], case+'/'+_PAGE_ERRORS[case]
    if case == 'lost':
        return 'lost', 'disconnect'
    if case in ('repeated', 'wrong-cursor'):
        return 'reject', '200/invalid_page'
    row = first if case == 'first' else second
    item = dict(id=row['id'], role=row['role'], type='message',
                content=[dict(type='input_text', text=value) for value in row['text']])
    return (dict(object='list', first_id=row['id'], last_id=row['id'],
                 has_more=case in ('first', 'reverse'), data=[item]), '200/page')


def input_page_rows(evidence, clients):
    versions = sdk_index(evidence)
    require(set(versions) == clients.keys(), 'Missing input page SDK')
    pages = list(_input_pages(evidence))
    cases = ('first', 'lost', 'explicit', *_PAGE_ERRORS, 'multi', 'wrong-cursor', 'repeated', 'reverse')
    for sdk in versions:
        results = clients[sdk]
        modes = ('node',) if sdk.startswith('node-') else ('sync', 'async_')
        auth = ('key',) if sdk == 'python-2.8.1' else ('key', 'workload')
        require(results.keys() == {'version', *modes} and results['version'] == sdk.split('-')[1],
                'Wrong input page SDK or mode')
        for mode in modes:
            records = results[mode]
            expected = {f'{a}/{kind}/{case}' for a in auth for kind in ('regular','beta') for case in cases}
            require(records.keys() == expected, 'Missing input page observation')
            for beta, rid, first, second in pages:
                path = INPUT_ROUTE + (BETA_SUFFIX if beta else '')
                for a in auth:
                    for case in cases:
                        label = f"{a}/{'beta' if beta else 'regular'}/{case}"
                        query = [['include[]', 'file_search_call.results'], ['include[]', 'web_search_call.results'],
                                 ['limit', '1'], ['order', 'desc' if case == 'reverse' else 'asc']]
                        if beta:
                            query.insert(0, ['beta', 'true'])
                        if case not in ('first', 'reverse'):
                            query.insert(0, ['after', first['id']])
                        header = 'responses_multi_agent=v1' if case == 'multi' else None
                        trace = [['GET', '/gateway'+INPUT_ROUTE.format(response_id=rid), query, '0', header]]
                        outcome, summary = _input_expected(case, first, second)
                        require(fingerprint(records[label]) == fingerprint(dict(trace=trace, outcome=outcome)),
                                f'Changed input page request, retry or reply for {sdk}/{mode}/{label}')
                        op = 'page_sync' if mode == 'sync' else 'page_async'
                        yield ('GET', path, sdk, 'sdk_get', op, 'json', a+'-'+case,
                               'offline_variant', 1, '0', summary, INPUT_PAGES)


def with_input_pages(evidence=EVIDENCE, *, clients=None):
    prefix = with_beta_recovery(evidence)
    require(prefix.encode() == (evidence/BETA_RECOVERY/'matrix.csv').read_bytes(),
            'Published beta recovery matrix changed')
    if clients is None:
        clients = bound_record(evidence, INPUT_PAGES, 'observed.json.gz')
    stream = io.StringIO()
    stream.write(prefix)
    csv.writer(stream, lineterminator='\n').writerows(input_page_rows(evidence, clients))
    return stream.getvalue()


CONVERSATION_PAGES = 'serve-conversation-pages-20261220'
MULTIPART_HELPERS = 'serve-multipart-receipt-helpers-20261221'
UPLOAD_SESSION = 'serve-upload-session-client-20261221'
FILE_CONTENT = 'serve-file-content-20261221'
TOOL_REPLAY = 'serve-stored-tool-order-20261221'
ITEM_READS = 'serve-conversation-item-read-20261221'
CURRENT_TABLE = lost.TABLE


def _conversation_origin(evidence):
    stage = evidence/'serve-tool-discovery-business-20261113'
    source = stage/'business.tar.gz'
    require(sha256(source.read_bytes()).hexdigest() ==
            json.loads((stage/'sha256.json').read_bytes())[source.name], 'Changed tool discovery history')
    with tarfile.open(source) as bundle:
        request = json.load(bundle.extractfile('business-02/conversation-items.request.json'))
        page = json.load(bundle.extractfile('business-02/conversation-items.wire'))
    items = page['data']
    require(request['action'] == 'conversation_items' and request['query'] == dict(order='asc', limit=100)
            and len(items) == len({row['id'] for row in items}) == 6
            and items[1]['type'] == 'tool_search_call' and items[3]['type'] == 'custom_tool_call'
            and page['first_id'] == items[0]['id'] and page['last_id'] == items[-1]['id']
            and page['has_more'] is False, 'Incomplete conversation fixture')
    return request['id'], page


def _conversation_expected(page):
    """Map each control to its last committed position, expected payload and summary."""
    items = page['data']

    def subset(rows, more=False):
        return dict(object='list', data=rows, has_more=more, first_id=rows[0]['id'] if rows else '',
                    last_id=rows[-1]['id'] if rows else '')

    yield 'captured', 0, page, '200/page'
    yield 'first', 0, subset(items[:2], True), '200/page'
    yield 'lost', 2, 'lost', 'disconnect'
    for number, code in {**_PAGE_ERRORS, '503':'conversation_read_memory_exhausted'}.items():
        deleted = number == '400'
        yield ('removed' if deleted else number, 2, [int(number), code, 'after' if deleted else None],
               number+'/'+code)
    yield 'explicit', 2, subset(items[2:4], True), '200/page'
    yield 'last', 4, subset(items[4:]), '200/page'
    yield 'empty', 6, subset([]), '200/empty'
    yield 'appended', 6, subset([dict(items[0], id='item_appended')]), '200/page'
    yield 'reattached', 6, 'reject', '200/repeated_item'
    yield 'mixed', 6, 'reject', '200/repeated_item'
    yield 'descending', 0, subset([items[5], items[4]], True), '200/page'


def conversation_page_rows(evidence, clients):
    versions = sdk_index(evidence)
    require(set(versions) == clients.keys(), 'Missing conversation SDK')
    cid, page = _conversation_origin(evidence)
    cases = list(_conversation_expected(page))
    for sdk in versions:
        results = clients[sdk]
        modes = ('node',) if sdk.startswith('node-') else ('sync', 'async_')
        auth = ('key',) if sdk == 'python-2.8.1' else ('key', 'workload')
        require(results.keys() == {'version', *modes} and results['version'] == sdk.split('-')[1],
                'Wrong conversation SDK or mode')
        for mode in modes:
            records = results[mode]
            expected = {a+'/'+case[0] for a in auth for case in cases}
            require(records.keys() == expected, 'Missing conversation observation')
            for a in auth:
                for case, processed, result, summary in cases:
                    query = [['limit', '100' if case == 'captured' else '2'],
                             ['order', 'desc' if case == 'descending' else 'asc']]
                    if case != 'captured':
                        query.insert(0, ['include[]', 'file_search_call.results'])
                    if processed:
                        query.insert(0, ['after', page['data'][processed-1]['id']])
                    label = a+'/'+case
                    trace = [['GET', '/gateway'+APPEND.format(conversation_id=cid), query, '0', None]]
                    require(fingerprint(records[label]) == fingerprint(dict(trace=trace, outcome=result)),
                            f'Changed conversation request, cursor or outcome for {sdk}/{mode}/{label}')
                    op = 'page_sync' if mode == 'sync' else 'page_async'
                    source = 'offline_sdk' if case == 'captured' else 'offline_variant'
                    yield ('GET', APPEND, sdk, 'sdk_get', op, 'json', a+'-'+case, source, 1, '0',
                           summary, CONVERSATION_PAGES)


def with_conversation_pages(evidence=EVIDENCE, *, clients=None):
    prefix = with_input_pages(evidence)
    require(prefix.encode() == (evidence/INPUT_PAGES/'matrix.csv').read_bytes(),
            'Published input page recovery matrix changed')
    if clients is None:
        clients = bound_record(evidence, CONVERSATION_PAGES, 'observed.json.gz')
    stream = io.StringIO()
    stream.write(prefix)
    csv.writer(stream, lineterminator='\n').writerows(conversation_page_rows(evidence, clients))
    return stream.getvalue()


def multipart_rows(evidence, data):
    fixture = 'serve-upload-integers-20261220'
    require(data['host'] == bound_record(evidence, fixture, 'host-link.json')['binary'] and
            data['ingress'] == bound_record(evidence, fixture, 'tls.json')['ingress'],
            'Unconfirmed file or TLS fixture')
    require(data['closed'] is True and data['ports_free'] is True and data['unchanged'] is True
            and data['protected'] == 13 and data['model_starts'] == 0, 'Unclean fixture')
    versions = sdk_index(evidence)
    modes = {sdk+'-'+mode: (sdk, mode) for sdk in versions
             for mode in (('node',) if sdk.startswith('node-') else ('sync', 'async'))}
    require(data['calls'].keys() == modes.keys(), 'Incomplete multipart clients')
    ids = set()
    sessions = {}

    def check_id(kind, value):
        require(isinstance(value, str) and re.fullmatch(kind+'_[0-9a-f]{32}', value)
                and value not in ids, 'Missing or reused '+kind)
        ids.add(value)

    for name, (sdk, mode) in modes.items():
        call = data['calls'][name]
        upload = call['upload']
        check_id('upload', upload)
        events = call['events']
        require(call['version'] == sdk.split('-')[1] and len(events) == 6 and
                all(len(e) == 7 for e in events), 'Unexpected multipart attempts')
        suffix = '_sync' if mode == 'sync' else '_async'
        for offset, kind, route, action in (
                (0, 'file', '/v1/files', 'create_file_once'),
                (3, 'part', '/v1/uploads/{upload_id}/parts', 'add_upload_part_once')):
            target = '/receipt'+route.format(upload_id=upload)
            lookup = target+'?q4t_replay_only=true'
            key = name+'-'+action
            resource = events[offset+1][5]
            check_id(kind, resource)
            require(events[offset:offset+3] == [
                ['POST', lookup, key+'-missing', '0', 409, 'stored_write_outcome_unknown', 'false'],
                ['POST', target, key, '0', 200, resource, None],
                ['POST', lookup, key, '0', 200, resource, None],
            ], 'Changed multipart key, retry, lookup or response for '+name)
            if kind == 'part':
                sessions[upload] = dict(parts=[resource], received=11)
            for action_name, case, outcome in (
                    ('lookup', 'checked_missing', '409/stored_write_outcome_unknown'),
                    ('submit', 'dropped_after_commit', 'disconnect'),
                    ('lookup', 'checked_explicit', '200/same_id')):
                yield ('POST', route, sdk, 'resource', action_name+suffix, 'multipart', case,
                       'native_tls_fixture', 1, '0', outcome, MULTIPART_HELPERS)
    require(sorted(ids) == data['resources'] and data['receipts'] == len(ids) == 30
            and sessions == data['sessions'], 'Multipart storage changed')


def with_multipart_helpers(evidence=EVIDENCE, *, clients=None):
    prefix = with_conversation_pages(evidence)
    require(prefix.encode() == (evidence/CONVERSATION_PAGES/'matrix.csv').read_bytes(),
            'Published conversation recovery matrix changed')
    if clients is None:
        lease = bound_record(evidence, MULTIPART_HELPERS, 'lease.json')
        require(lease['status'] == 'COMPLETED' and lease['child_returncode'] == lease['conflicts'] == 0
                and lease['lease_inherited_by_child'] is True, 'Interrupted TLS run')
        clients = bound_record(evidence, MULTIPART_HELPERS, 'tls.json')
    stream = io.StringIO()
    stream.write(prefix)
    csv.writer(stream, lineterminator='\n').writerows(multipart_rows(evidence, clients))
    return stream.getvalue()


def upload_session_rows(evidence, data):
    prior = bound_record(evidence, MULTIPART_HELPERS, 'tls.json')
    require(all(data[k] == prior[k] for k in ('host','ingress','protected','model_starts')) and
            data['unchanged'] is data['ports_free'] is data['closed'] is True, 'Upload fixture changed')
    modes = {sdk+'-'+mode: (sdk, mode) for sdk in sdk_index(evidence)
             for mode in (('node',) if sdk.startswith('node-') else ('sync', 'async'))}
    require(modes.keys() == data['calls'].keys(), 'Incomplete Upload clients')
    base = '/v1/uploads'
    actions = base+'/{upload_id}/'
    content = b'four\x00two\n\xff\x80'
    files, resources, sessions = set(), set(), {}
    for name, (sdk, mode) in modes.items():
        client = data['calls'][name]
        events = client['events']
        require(client['version'] == sdk.split('-')[1] and len(events) == 10 and
                all(len(event) == 9 for event in events), 'Unexpected Upload attempts')
        require(client['other'] == [409, 'stored_write_outcome_unknown'] and
                client['download_status'] == 200 and client['download'] == sha256(content).hexdigest(),
                'Cross-client receipt or wrong assembled content')
        cancelled, upload, tail, head = (events[i][4] for i in (0,4,6,7))
        file = events[8][6]
        for item, prefix in zip((cancelled,upload,tail,head,file), ('upload','upload','part','part','file')):
            require(isinstance(item, str) and re.fullmatch(prefix+'_[0-9a-f]{32}', item)
                    and item not in resources, 'Invalid or reused Upload resource')
            resources.add(item)
        files.add(file)
        sessions[cancelled] = dict(status='cancelled',file=None,parts=[],received=0)
        sessions[upload] = dict(status='completed',file=file,parts=[head,tail],received=len(content))
        a, b = name+'-unused', name+'-use'
        suffix = '_sync' if mode == 'sync' else '_async'
        # The HTTP 200 on a previously cancelled key must not open a new session.
        controls = (
            ('', a, cancelled, 'pending', 'resource', 'submit', 'fresh', '200/pending'),
            ('cancel', None, cancelled, 'cancelled', 'sdk_post', 'single_write', 'stop', '200/cancelled'),
            ('', a, cancelled, 'cancelled', 'resource', 'submit', 'already_closed', '200/rejected_terminal'),
            ('', a, cancelled, 'cancelled', 'sdk_post', 'lookup', 'closed', '200/cancelled'),
            ('', b, upload, 'pending', 'resource', 'submit', 'lost_creation', 'disconnect'),
            ('', b, upload, 'pending', 'sdk_post', 'lookup', 'lost_id', '200/same_id'),
            ('parts', name+'-part-1', tail, None, 'resource', 'submit', 'tail_first', '200/part'),
            ('parts', name+'-part-0', head, None, 'resource', 'submit', 'head_second', '200/part'),
            ('complete', None, upload, 'completed', 'sdk_post', 'single_write', 'lost_completion', 'disconnect'),
            ('', b, upload, 'completed', 'sdk_post', 'lookup', 'assembled', '200/completed'),
        )
        for event, (action,key,resource,status,access,operation,case,outcome) in zip(events, controls):
            path = actions+action if action else base
            parent = cancelled if action == 'cancel' else upload
            target = '/receipt'+path.format(upload_id=parent)
            require(event == [target,key,'0',200,resource,status,file if status == 'completed' else None,
                              outcome == 'disconnect','POST'], 'Changed Upload sequence for '+name+'/'+case)
            media = 'multipart' if action == 'parts' else 'empty' if action == 'cancel' else 'json'
            yield ('POST',path,sdk,access,operation+suffix,media,case,'native_tls_fixture',
                   1,'0',outcome,UPLOAD_SESSION)
    require(data['sessions'] == sessions and data['files'] == sorted(files) and data['receipts'] == 40,
            'Changed stored order, file count or receipts')


def with_upload_sessions(evidence=EVIDENCE, *, clients=None):
    prefix = with_multipart_helpers(evidence)
    require(prefix.encode() == (evidence/MULTIPART_HELPERS/'matrix.csv').read_bytes(),
            'Published multipart matrix changed')
    if clients is None:
        lease = bound_record(evidence, UPLOAD_SESSION, 'lease.json')
        require(lease['status'] == 'COMPLETED' and lease['child_returncode'] == lease['conflicts'] == 0
                and lease['lease_inherited_by_child'] is True, 'Interrupted Upload run')
        clients = bound_record(evidence, UPLOAD_SESSION, 'tls.json')
    stream = io.StringIO()
    stream.write(prefix)
    csv.writer(stream, lineterminator='\n').writerows(upload_session_rows(evidence, clients))
    return stream.getvalue()


def file_content_rows(evidence, data):
    prior = bound_record(evidence, UPLOAD_SESSION, 'tls.json')
    require(all(data[k] == prior[k] for k in ('host','ingress','protected','model_starts')) and
            data['unchanged'] is data['ports_free'] is data['closed'] is True, 'File fixture changed')
    modes = {sdk+'-'+mode: (sdk, mode) for sdk in sdk_index(evidence)
             for mode in (('node',) if sdk.startswith('node-') else ('sync', 'async'))}
    require(modes.keys() == data['calls'].keys(), 'Incomplete File clients')
    issued = (evidence/'serve-combined-delivery-20261217/issued.json').read_bytes()
    require(sha256(issued).hexdigest() == '43ffb1a8d8b2a676c0b748c66f5c32d1151c69648b2698624019afe80527ba83',
            'Release record changed')
    payloads = dict(record=issued, binary=bytes(range(256))*4097, empty=b'')
    files = data['files']
    require(files.keys() == payloads.keys(), 'Unexpected download objects')
    ids = set()
    for label, content in payloads.items():
        entry = files[label]
        ident = entry['file_id']
        require(isinstance(ident,str) and re.fullmatch('file_[0-9a-f]{32}',ident) and ident not in ids
                and entry['bytes'] == len(content) and entry['sha256'] == sha256(content).hexdigest(),
                'Wrong file identity or expected content')
        ids.add(ident)
    require(sorted(ids) == data['stored'], 'File inventory changed')
    path = '/v1/files/{file_id}/content'
    for name, (sdk, mode) in modes.items():
        call = data['calls'][name]
        require(call['version'] == sdk.split('-')[1] and len(call['events']) == len(call['results']) == 5,
                'Unexpected File download attempts')
        for index, case in enumerate(('record','binary','empty','wrong','other')):
            file = files.get(case,files['record'])
            status = 404 if case == 'other' else 200
            result = {'wrong':'rejected','other':'object_not_found'}.get(case,file['sha256'])
            target = '/receipt'+path.format(**file)
            require(call['events'][index] == ['GET',target,'identity','0',status]
                    and call['results'][index] == [case,result], 'File download mismatch for '+name+'/'+case)
            action = 'verify' if case == 'binary' else 'read'
            operation = action+('_sync' if mode == 'sync' else '_async')
            outcome = {'wrong':'200/digest_mismatch','other':'404/object_not_found'}.get(case,'200/verified')
            yield ('GET',path,sdk,'resource',operation,'binary',case,'native_tls_fixture',
                   1,'0',outcome,FILE_CONTENT)


def with_file_content(evidence=EVIDENCE, *, clients=None):
    prefix = with_upload_sessions(evidence)
    require(prefix.encode() == (evidence/UPLOAD_SESSION/'matrix.csv').read_bytes(),
            'Published upload session matrix changed')
    if clients is None:
        lease = bound_record(evidence, FILE_CONTENT, 'lease.json')
        require(lease['status'] == 'COMPLETED' and lease['child_returncode'] == lease['conflicts'] == 0
                and lease['lease_inherited_by_child'] is True, 'Interrupted File run')
        clients = bound_record(evidence, FILE_CONTENT, 'tls.json')
    stream = io.StringIO()
    stream.write(prefix)
    csv.writer(stream, lineterminator='\n').writerows(file_content_rows(evidence, clients))
    return stream.getvalue()


def tool_replay_rows(evidence, clients):
    """Index one explicit GET per selected cut. The preceding suffix is a control."""
    versions = sdk_index(evidence)
    require(clients.keys() == set(versions), 'Incomplete replay SDKs')
    route = '/v1/responses/{response_id}'
    with (evidence/METHODS).open(newline='') as source:
        access = {(r['sdk'], '/v1'+r['path']): r['sdk_access']
                  for r in csv.DictReader(source) if r['method'] == 'GET'}
    arguments = 'Function arguments differ from declaration'
    mismatch = 'Replay differs from observed terminal'
    # Final numeric cuts from the recorded prompt, stored answer and paired
    # same-batch / later-generation files and MCP fixtures.
    cases = {
        'project-call': ('resp_81b7f738ae7178422eb59bf2d551564c', 30, 'delivered'),
        'project-answer': ('resp_d529eb1a20987b000e8c730a33610a6e', 17, 'delivered'),
        'file-same-missing': ('resp_docs', 11, arguments),
        'file-next-missing': ('resp_docs', 11, 'delivered'),
        'mcp-same-missing': ('resp_docs', 12, arguments),
        'mcp-next-missing': ('resp_docs', 12, 'delivered'),
        'invalid-call': ('resp_docs', 11, mismatch),
        'invalid-arguments': ('resp_docs', 11, mismatch),
    }
    outcomes = {'delivered':'completed', arguments:'invalid_arguments', mismatch:'changed_terminal'}
    for sdk in versions:
        modes = ('node',) if sdk.startswith('node-') else ('sync', 'asynchronous')
        require(clients[sdk].keys() == set(modes), 'Missing replay reader')
        for mode in modes:
            records = clients[sdk][mode]
            require(len(records) == 2*len(cases), 'Incomplete replay checks')
            for beta in (False, True):
                path = route + (BETA_SUFFIX if beta else '')
                query = dict(stream='true', beta='true') if beta else dict(stream='true')
                method = access.get((sdk, path))
                require(method == 'resource' or (beta and method == 'generic'), 'Unknown replay accessor')
                adapter = 'resource' if method == 'resource' else 'resource_query'
                for case, (rid, last, state) in cases.items():
                    name = case + ('-beta' if beta else '-ordinary')
                    attempt = ['GET', route.format(response_id=rid), query, '0', adapter]
                    require(records.get(name) == [[[True], 'delivered', True, last],
                                                   [[True], state, True, last], [attempt]],
                            'Replay target, result or cursor changed for '+sdk+'/'+name)
                    action = 'replay_sync' if mode == 'sync' else 'replay_async'
                    yield ('GET', path, sdk, adapter, action, 'sse', name, 'offline_variant',
                           1, '0', '200/'+outcomes[state], TOOL_REPLAY)


def with_tool_replay(evidence=EVIDENCE, *, clients=None):
    prefix = with_file_content(evidence)
    require(prefix.encode() == (evidence/FILE_CONTENT/'matrix.csv').read_bytes(),
            'Published file content matrix changed')
    if clients is None:
        clients = bound_record(evidence, TOOL_REPLAY, 'indexed.json.gz')
    stream = io.StringIO()
    stream.write(prefix)
    csv.writer(stream, lineterminator='\n').writerows(tool_replay_rows(evidence, clients))
    return stream.getvalue()


def with_response_streams(evidence=EVIDENCE):
    prefix = with_tool_replay(evidence)
    require(prefix.encode() == (evidence/TOOL_REPLAY/'matrix.csv').read_bytes(),
            'Published tool replay matrix changed')
    stream = io.StringIO()
    stream.write(prefix)
    csv.writer(stream, lineterminator='\n').writerows(responses.rows(evidence, responses.inputs(evidence)))
    return stream.getvalue()


def conversation_item_rows(evidence, clients):
    """Only index wire observations. Keep field permutations in the separate controls."""
    originals = bound_record(evidence, 'serve-history-function-contract-20261221', 'references.json')
    expected = {}
    for name, label in (('captured', 'null-item'), ('strict', 'strict-item')):
        record = originals[label]
        path, value = record['task']['path'], record['reply']['value']
        require(record['task']['op'] == 'GET' and record['reply']['status'] == 200
                and value['type'] == 'function_call_output' and path.endswith('/items/'+value['id']),
                'Changed native conversation item')
        expected[name] = (path, value, '200/item')
    target = expected['captured'][0]
    expected['lost'] = (target, 'lost', 'disconnect')
    for number, code in {**_PAGE_ERRORS, '503':'conversation_read_memory_exhausted'}.items():
        expected[number] = (target, [int(number), code, None], number+'/'+code)
    expected['explicit'] = expected['captured']
    for name in ('wrong-id', 'duplicate-id', 'partial', 'truncated', 'projection', 'empty', 'unrecognized'):
        expected[name] = (target, 'reject', ('206/' if name == 'partial' else '200/')+name)

    versions = sdk_index(evidence)
    require(set(versions) == clients.keys(), 'Missing conversation item SDK')
    for sdk in versions:
        results = clients[sdk]
        modes = ('node',) if sdk.startswith('node-') else ('sync', 'async_')
        auth = ('key',) if sdk == 'python-2.8.1' else ('key', 'workload')
        require(results.keys() == {'version', *modes} and results['version'] == sdk.split('-')[1],
                'Wrong item SDK or mode')
        for mode in modes:
            records = results[mode]
            require(records.keys() == {a+'/'+key for a in auth for key in expected},
                    'Missing conversation item observation')
            for a in auth:
                for case, (path, result, summary) in expected.items():
                    label = a+'/'+case
                    trace = [['GET', '/gateway'+path, [], '0', None]]
                    require(fingerprint(records[label]) == fingerprint(dict(trace=trace, outcome=result)),
                            f'Changed item target, retry or outcome for {sdk}/{mode}/{label}')
                    op = 'item_sync' if mode == 'sync' else 'item_async'
                    source = 'offline_sdk' if case in ('captured', 'strict') else 'offline_variant'
                    yield ('GET', ITEM, sdk, 'sdk_get', op, 'json', a+'-'+case, source, 1, '0',
                           summary, ITEM_READS)


def with_conversation_items(evidence=EVIDENCE, *, clients=None):
    prefix = with_response_streams(evidence)
    require(prefix.encode() == (evidence/responses.TABLE/'matrix.csv').read_bytes(),
            'Published stream recovery matrix changed')
    if clients is None:
        clients = bound_record(evidence, ITEM_READS, 'observed.json.gz')
    stream = io.StringIO()
    stream.write(prefix)
    csv.writer(stream, lineterminator='\n').writerows(conversation_item_rows(evidence, clients))
    return stream.getvalue()


def with_beta_delete(evidence=EVIDENCE):
    prefix = with_conversation_items(evidence)
    require(prefix.encode() == (evidence/ITEM_READS/'matrix.csv').read_bytes(),
            'Published conversation item matrix changed')
    business = bound_record(evidence, beta_delete.TABLE, 'observation.json.gz')['business']
    stream = io.StringIO()
    stream.write(prefix)
    csv.writer(stream, lineterminator='\n').writerows(beta_delete.rows(sdk_index(evidence), business))
    return stream.getvalue()


def with_recorded_terminals(evidence=EVIDENCE):
    prefix = with_beta_delete(evidence)
    require(prefix.encode() == (evidence/beta_delete.TABLE/'matrix.csv').read_bytes(),
            'Published beta deletion matrix changed')
    stream = io.StringIO()
    stream.write(prefix)
    csv.writer(stream, lineterminator='\n').writerows(recorded.rows(evidence, recorded.load(evidence)))
    return stream.getvalue()


def with_loss_reads(evidence=EVIDENCE):
    prefix = with_recorded_terminals(evidence)
    require(prefix.encode() == (evidence/recorded.TABLE/'matrix.csv').read_bytes(),
            'Published terminal recovery matrix changed')
    stream = io.StringIO()
    stream.write(prefix)
    csv.writer(stream, lineterminator='\n').writerows(lost.rows(evidence, *lost.load(evidence)))
    return stream.getvalue()


def select(table, *, sdk=None, path=None, operation=None, error_code=None,
           method=None, source=None, access=None):
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=COLUMNS, lineterminator='\n')
    writer.writeheader()
    for row in csv.DictReader(io.StringIO(table)):
        if any(value is not None and row[key] != value for key, value in
               [('sdk', sdk), ('path', path), ('operation', operation),
                ('method', method), ('source', source), ('sdk_access', access)]):
            continue
        if error_code is None or row['outcome'].split('/')[-1] == error_code:
            writer.writerow(row)
    return output.getvalue()


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--check', action='store_true', help='Verify the entire published table')
    cli.add_argument('--method', type=str.upper)
    cli.add_argument('--source')
    cli.add_argument('--access', choices=['resource', 'resource_query', 'sdk_get', 'sdk_post', 'sdk_delete'])
    cli.add_argument('--sdk')
    cli.add_argument('--path')
    cli.add_argument('--operation')
    cli.add_argument('--error-code')
    opts = cli.parse_args()
    filters = (opts.sdk, opts.path, opts.operation, opts.error_code, opts.method, opts.source, opts.access)
    if opts.check and any(v is not None for v in filters):
        cli.error('--check verifies the full table and cannot be combined with filters')
    table = with_loss_reads()
    if opts.check:
        require((EVIDENCE/CURRENT_TABLE/'matrix.csv').read_bytes() == table.encode(), 'Stale recovery matrix')
    else:
        print(select(table, sdk=opts.sdk, path=opts.path, operation=opts.operation,
                     error_code=opts.error_code, method=opts.method, source=opts.source,
                     access=opts.access), end='')

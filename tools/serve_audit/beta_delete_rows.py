"""Verify beta DELETE loss observations without attributing a lost result."""
import re

from tools.serve_audit.creation_recovery_matrix import fingerprint, require


TABLE = 'serve-beta-delete-retry-20261221'
TARGET = '/v1/responses/{response_id}?beta=true'
MULTI = 'responses_multi_agent=v1'
UNKNOWN = 'stored_write_outcome_unknown'
AGENT = {('node-7.47.0', 'node'), ('python-3.55.1', 'async')}


def rows(versions, business):
    """Each reported pair includes an SDK attempt that may never reach TLS."""
    events = iter(business['events'])
    ids = set()
    requests = 0

    def call(label, path, status, beta=None, *, tenant='alpha', post=False):
        nonlocal requests
        event = next(events, {})
        require((event.get('name'), event.get('tenant'), event.get('method'), event.get('path'),
                 event.get('beta'), event.get('status')) ==
                (label, tenant, 'POST' if post else 'GET', path, beta, status),
                'Changed beta resource or tenant for ' + label)
        requests += 1
        if status == 404:
            require(event['body']['error']['code'] == 'object_not_found', 'Unexpected visibility error')
        return event['body']

    for tag, beta, owner in [('plain', None, ('python-3.55.1', 'sync')),
                             ('agent', MULTI, ('node-7.47.0', 'node'))]:
        item = call(tag+'-create', '/v1/responses?beta=true', 200, beta, post=True)
        rid = item['id']
        require(re.fullmatch(r'resp_[0-9a-f]{32}', rid) and rid not in ids
                and item['status'] == 'completed', 'Missing separate stored beta object')
        ids.add(rid)
        path = TARGET.format(response_id=rid)
        if not beta:
            call('foreign', path, 404, tenant='beta')
        original = call(tag+'-before', path, 200, beta)
        require(original['id'] == rid and original['output'] == item['output']
                and original['status'] == 'completed', 'Wrong stored response before retries')
        clients = [(version, mode) for version in sorted(versions)
                   for mode in (('node',) if version.startswith('node-') else ('sync', 'async'))
                   if ((version, mode) in AGENT) == bool(beta)]
        for sdk, mode, loss in [(*client, 'before') for client in clients] + [(*owner, 'after')]:
            committed = loss == 'after'
            if committed:
                retained = call(tag+'-retained', path, 200, beta)
                require(fingerprint(retained) == fingerprint(original), 'Retry changed the original object')
            report = next(events, {})
            access = 'sdk_delete' if sdk.startswith(('python-2.', 'node-6.')) else 'resource'
            require((report.get('sdk'), report.get('mode'), report.get('access'), report.get('loss'),
                     report.get('status'), report.get('code')) == (sdk, mode, access, loss, 409, UNKNOWN)
                    and len(report['calls']) == 2, 'Missing or unexpected automatic retry')
            first, retry = report['calls']
            request = dict(method='DELETE', path=path, beta=beta)
            expected = dict(request, count='0')
            if committed:
                expected.update(status=200, retry=[], body=dict(id=rid, object='response.deleted', deleted=True))
            require(fingerprint(first) == fingerprint(expected), 'Changed original request or deletion receipt')
            require(all(retry.get(k) == v and k in retry for k, v in dict(request, count='1').items())
                    and retry['status'] == 409 and retry['retry'] == ['false']
                    and retry['body']['error']['code'] == UNKNOWN, 'Unsafe beta retry response')
            requests += 1 + int(committed)
            op = 'automatic_retry_sync' if mode == 'sync' else 'automatic_retry_async'
            case = 'lost_reply' if committed else 'lost_request'
            yield ('DELETE', TARGET, sdk, access, op, 'json', case, 'thor_tls',
                   2, '0 1', '409/' + UNKNOWN, TABLE)
        call(tag+'-gone', path, 404, beta)

    reply = call('chat', '/v1/chat/completions', 200, tenant='beta', post=True)
    choice = reply['choices'][0]
    require(choice['finish_reason'] == 'stop' and choice['message']['content'].strip() == '794'
            and not list(events) and requests == business['requests'] == 24 and business['generations'] == 3,
            'Changed request budget or post-delete service continuity')

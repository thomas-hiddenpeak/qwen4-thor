"""Join Responses SDK error receipts by exact method, query selector and version."""
import argparse
from collections import Counter, defaultdict
import csv
import gzip
import io
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
if not __package__:
    sys.path.insert(0, str(ROOT))

from tools.serve_audit import response_recovery_rows as streams
from tools.serve_audit import sdk_recovery_matrix as sdk_matrix

EVIDENCE = ROOT / 'docs/evidence'
HISTORY = EVIDENCE / 'serve-stored-tool-order-20261221'
RUN = EVIDENCE / 'serve-response-sdk-error-index-20261221'
SDK = {'python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1', 'node-6.34.0', 'node-7.47.0'}
PATHS = {
    ('POST', ''): 'create', ('POST', '/compact'): 'compact', ('POST', '/input_tokens'): 'count',
    ('GET', '/{response_id}'): 'get', ('GET', '/{response_id}/input_items'): 'items',
    ('POST', '/{response_id}/cancel'): 'cancel', ('DELETE', '/{response_id}'): 'delete',
}
OPS = {(method, '/v1/responses' + suffix + selector):
       action + ('/beta' if selector else '/ordinary')
       for (method, suffix), action in PATHS.items() for selector in ('', '?beta=true')}
CODE = {400: ('invalid_request', 'invalid_request_error', 'BadRequestError'),
        404: ('object_not_found', 'invalid_request_error', 'NotFoundError'),
        503: ('capacity_exhausted', 'service_unavailable_error', 'InternalServerError')}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def load(name):
    return json.loads(gzip.decompress((RUN / (name + '.json.gz')).read_bytes()))


def sources():
    def table(name):
        return list(csv.DictReader(io.StringIO((HISTORY / name).read_text())))
    source = EVIDENCE / 'serve-structured-timeout-ops-20261216/http.json.gz'
    denial = json.loads(gzip.decompress(source.read_bytes()))['foreign']
    require(denial['status'] == 404 and denial['method'] == 'GET' and
            denial['path'].startswith('/v1/responses/resp_') and '?' not in denial['path'] and
            json.loads(denial['body'])['error']['code'] == 'object_not_found', 'Wrong recorded denial')
    return table('sdk.csv'), table('matrix.csv'), load('before'), load('after'), denial['path']


def observations(sdk, recovery):
    rows = {}
    detail = defaultdict(list)
    for r in sdk:
        if not r['path'].startswith('/responses'):
            continue
        key = r['method'], r['target'], r['sdk']
        require(key not in rows and r['target'] == '/v1' + r['path'], 'Duplicate or retargeted SDK row')
        rows[key] = r
    expected = {(*operation, tag) for operation in OPS for tag in SDK}
    require(rows.keys() == expected, 'Incomplete SDK matrix')
    for event in recovery:
        if event['path'].startswith('/v1/responses'):
            key = event['method'], event['path'], event['sdk']
            require(key in rows, 'Unexpected recovery selector or SDK')
            detail[key].append(event)
    for key, row in rows.items():
        events = detail[key]
        require(events and len(events) == int(row['observations']), 'Incorrect recovery count')
        for column, source in [('operations', 'operation'), ('sources', 'source'), ('outcomes', 'outcome'),
                               ('observed_access', 'sdk_access'), ('evidence', 'evidence')]:
            values = ' '.join(sorted({e[source] for e in events}))
            require(row[column] == values, 'Different recovery ' + column)
    return rows, detail


def check_exchange(record, key, mode, access, path, status, param=None):
    method, _, sdk = key
    code, error_type, exception = CODE[status]
    expected = dict(access=access, attempts=[[method, path, '0']], status=status, code=code, error_type=error_type,
                    exception=exception, param=param, trace='fixture-request')
    require(record == expected, f'Changed SDK request or exception for {sdk} {mode} {method} {path}')
    return '/'.join(str(x) for x in (status, code, param or '-', exception, record['attempts'][0][2]))


def build(sdk, recovery, before, after, denial, *, stream_results=False, recorded_results=False):
    rows, detail = observations(sdk, recovery)
    require(before.keys() == after.keys() == SDK, 'Missing or unexpected SDK')
    samples = {op + '/' + kind for op in OPS.values() for kind in ('invalid', 'capacity')}
    samples |= {op + '/guard' for op in OPS.values() if op.split('/')[0] in ('cancel', 'delete')}
    samples.add('get/ordinary/denial')
    index = []
    for key, row in sorted(rows.items()):
        method, target, tag = key
        modes = {'node'} if tag.startswith('node-') else {'sync', 'asynchronous'}
        require(after[tag].keys() == before[tag].keys() == modes, 'Incomplete SDK modes')
        op = OPS[method, target]
        access = row['sdk_access']
        require(access in ('resource', 'generic'), 'Unknown SDK method access')
        invalid = target.format(response_id='resp_' + 'a'*124)
        param = 'response_id' if '{response_id}' in target else 'unknown_option'
        actual_denial = guard = ''
        for mode in sorted(modes):
            original, result = before[tag][mode], after[tag][mode]
            require(original.keys() == result.keys() == samples, 'Incomplete error observations')
            for kind in ('invalid', 'capacity', 'denial'):
                sample = op + '/' + kind
                if sample in samples:
                    require(original[sample] == result[sample], 'Regression on direct SDK error')
            cpu = check_exchange(result[op+'/invalid'], key, mode, access, invalid, 400, param)
            pressure = check_exchange(result[op+'/capacity'], key, mode, access,
                                      target.format(response_id='resp_known'), 503)
            if op == 'get/ordinary':
                actual_denial = check_exchange(result[op+'/denial'], key, mode, access, denial, 404)
            if op+'/guard' in samples:
                local = dict(access=access, attempts=[], exception='TypeError' if mode == 'node' else 'ValueError')
                require(result[op+'/guard'] == local, 'Invalid response ID reached the transport')
                if op.endswith('/beta'):
                    require(original[op+'/guard'] == local, 'Incorrect beta baseline')
                else:
                    check_exchange(original[op+'/guard'], key, mode, access, invalid, 400, param)
                guard = local['exception'] + '/0'
        history = ' '.join(part for part in row['historical_http_status_counts'].split()
                           if 400 <= int(part.partition('=')[0]) < 600)
        errors = Counter((e['source'], e['outcome']) for e in detail[key]
                         if e['outcome'].startswith(('4', '5')))
        counts = ' '.join(f'{src}/{value}={count}' for (src, value), count in sorted(errors.items()))
        index.append(dict(method=method, target=target, sdk=tag, sdk_access=access,
                          modes=' '.join(sorted(modes)), historical_errors=history,
                          device_error_context=row['device_error_context'], prior_error_replay=row['replayed_sdk_error'],
                          recovery_observations=len(detail[key]), recovery_errors=counts,
                          native_cpu_400=cpu, offline_503=pressure, recorded_body_404=actual_denial,
                          invalid_id_guard=guard))
        if stream_results:
            # HTTP status alone does not describe a stream. A verified
            # reopen also must not erase the original application failure.
            reads = Counter(e['outcome'] for e in detail[key] if e['evidence'] == streams.STREAM)
            reopens = Counter(e['case'].rsplit('/', 1)[-1] for e in detail[key]
                              if e['evidence'] == streams.PROJECT)
            index[-1]['stream_results'] = ' '.join(f'{k}={v}' for k, v in sorted(reads.items()))
            index[-1]['verified_reopen_after'] = ' '.join(f'{k}={v}' for k, v in sorted(reopens.items()))
        if recorded_results:
            retained = Counter((e['operation'].rsplit('_', 1)[0], e['outcome'])
                               for e in detail[key] if e['evidence'] == sdk_matrix.recovery.recorded.TABLE
                               and e['source'] == 'recorded_thor_memory')
            index[-1]['recorded_terminal_reads'] = ' '.join(
                f'{operation}/{outcome}={count}' for (operation, outcome), count in sorted(retained.items()))
    out = io.StringIO(newline='')
    writer = csv.DictWriter(out, fieldnames=list(index[0]), lineterminator='\n')
    writer.writeheader()
    writer.writerows(index)
    return out.getvalue()


def current(*, table=streams.TABLE):
    """No argument reproduces the original stream-results publication."""
    original = sources()
    require(build(*original).encode() == (RUN/'errors.csv').read_bytes(), 'Original Responses index changed')
    # Join the actual observations, even for a query for just one version.
    # Cross-check both published tables before reducing them to counts.
    builders = {streams.TABLE: sdk_matrix.recovery.with_response_streams,
                sdk_matrix.recovery.recorded.TABLE: sdk_matrix.recovery.with_recorded_terminals}
    require(table in builders, 'Unknown Responses error snapshot')
    detail = builders[table]()
    catalogue = sdk_matrix.join(observations=detail, **sdk_matrix.inputs())
    for name, body in (('matrix', detail), ('sdk', catalogue)):
        require(body.encode() == (EVIDENCE/table/(name + '.csv')).read_bytes(),
                'Stale Responses ' + name)
    return build(csv.DictReader(io.StringIO(catalogue)), csv.DictReader(io.StringIO(detail)),
                 *original[2:], stream_results=True, recorded_results=table != streams.TABLE)


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--method', type=str.upper)
    cli.add_argument('--path', help='Exact target, including ?beta=true where applicable')
    cli.add_argument('--sdk')
    args = cli.parse_args()
    table = sdk_matrix.recovery.CURRENT_TABLE
    rendered = current(table=table)
    require(rendered.encode() == (EVIDENCE/table/'errors.csv').read_bytes(),
            'Regenerate Responses error index')
    if any(vars(args).values()):
        print(sdk_matrix.select(rendered, **vars(args)), end='')
    else:
        print('84 Responses method and version rows including 42 beta rows')

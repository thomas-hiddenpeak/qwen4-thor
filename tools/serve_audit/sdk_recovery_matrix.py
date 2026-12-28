"""Join SDK business evidence to recovery observations by exact method, target and version."""
import argparse
from collections import Counter, defaultdict
import csv
from hashlib import sha256
import io
import json
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.serve_audit import stored_write_matrix as recovery
from tools.serve_audit.creation_recovery_matrix import EVIDENCE, METHODS, require, sdk_index

BETA = recovery.BETA_SUFFIX
METHOD_RECEIPT = 'serve-combined-delivery-20261217/issued.json'
EXTENSIONS = {
    ('POST', '/v1/prompts'), ('POST', '/v1/prompts/{prompt_id}'),
    ('DELETE', '/v1/prompts/{prompt_id}'), ('POST', '/v1/prompts/{prompt_id}/versions'),
    ('DELETE', '/v1/realtime/traces/{trace_id}'), ('POST', '/v1/realtime/translations/calls'),
    ('POST', '/v1/chatkit'), ('POST', '/v1/chatkit/attachments'),
}
EXTRA = ('scope', 'target', 'publication_revision', 'declaration', 'source_headers',
         'observations', 'single_attempt_only', 'observed_access', 'operations', 'sources', 'outcomes', 'evidence')


def api_index(spec):
    index = {}
    for path, group in spec['paths'].items():
        for method in ('get', 'post', 'delete', 'put', 'patch'):
            if method not in group:
                continue
            op = group[method]
            params = op.get('parameters', [])
            headers = sorted(p['name'] for p in params if p.get('in') == 'header' and
                             p['name'] in ('Idempotency-Key', 'X-Stainless-Retry-Count'))
            key = (method.upper(), path)
            index[key] = ' '.join(headers)
            # The selector is a distinct SDK route. Never strip arbitrary queries.
            if (path == '/v1/responses' or path.startswith('/v1/responses/')) and any(
                    p.get('in') == 'query' and p.get('name') == 'beta'
                    and p.get('schema', {}).get('enum') == ['true'] for p in params):
                index[method.upper(), path+BETA] = index[key]
    return index


def join(business, observations, versions, reference, declared):
    reader = csv.DictReader(io.StringIO(business))
    require(reader.fieldnames and reader.fieldnames[:4] == ['method', 'path', 'sdk', 'sdk_access'],
            'Wrong SDK matrix')
    index = {}
    for item in reader:
        key = (item['method'], '/v1'+item['path'], item['sdk'])
        require(key not in index and item['sdk'] in versions and
                item['sdk_access'] in ('resource', 'generic', 'legacy_cancel'), 'Duplicate or unknown SDK row')
        index[key] = item
    official = {(m, p) for m, p, _ in index}
    require(len(official) == reference['required_methods'] and len(index) == len(official) * len(versions)
            and official.isdisjoint(EXTENSIONS), 'Incomplete SDK index or stale extension list')
    pending = set(reference['pending_methods'])
    extra_codes = {(a['method'], '/v1'+a['path']) for a in reference['keyed_receipts']}
    missing = official - declared.keys()
    require({m + ' ' + p[3:] for m, p in missing} == pending and extra_codes <= official - missing
            and len(official) - len(missing) == reference['declared_methods']
            and len(official) - len(missing) - len(extra_codes) == reference['exact_success_declarations'],
            'Check issued success declarations before publishing')
    require(EXTENSIONS <= declared.keys(), 'Extension missing from source OpenAPI')
    for method, target in sorted(EXTENSIONS):
        for sdk in versions:
            index[method, target, sdk] = dict(method=method, path=target[3:], sdk=sdk)

    details = defaultdict(list)
    records = csv.DictReader(io.StringIO(observations))
    require(tuple(records.fieldnames or ()) == recovery.COLUMNS, 'Wrong recovery matrix')
    for event in records:
        key = event['method'], event['path'], event['sdk']
        require(key in index and key[:2] not in missing, 'Unmatched recovery method, query or SDK')
        details[key].append(event)
    # Keep older catalogues intact. A synthetic stream, HTTP 200 or a result
    # for another selector cannot establish replay of a retained terminal.
    replayed = recovery.recorded.coverage(details, versions, index)
    for operation, control in declared.items():
        if (control or operation in EXTENSIONS or operation[1].endswith(BETA)
                or operation in official and operation[0] != 'GET'):
            require(all((*operation, version) in details for version in versions),
                    'Missing per-SDK observation for '+str(operation))

    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=reader.fieldnames+list(EXTRA), lineterminator='\n')
    writer.writeheader()
    for (method, path, sdk), row in index.items():
        op = method, path
        extension = op in EXTENSIONS
        events = details[method, path, sdk]
        if (method, path, sdk) in replayed:
            row['recorded_terminal_replay'] = ' '.join(recovery.recorded.STATES)

        def values(field):
            return ' '.join(sorted({r[field] for r in events}))

        state = ('outside_reference' if extension else 'pending' if op in missing else
                 'additional_keyed_success' if op in extra_codes else 'exact_success')
        sender_only = bool(events) and all(r['operation'].startswith('single_write_') for r in events)
        writer.writerow(dict(row, scope='extension' if extension else 'official', target=path,
            publication_revision=reference['publication']['publication_revision'], declaration=state,
            source_headers=declared.get(op, ''), observations=len(events),
            single_attempt_only='yes' if sender_only else '', observed_access=values('sdk_access'), operations=values('operation'),
            sources=values('source'), outcomes=values('outcome'), evidence=values('evidence')))
    return stream.getvalue()


def method_reference(evidence):
    # All snapshots extend the same SDK catalogue. A later registration
    # can reuse its declarations without issuing the keyed results again.
    first = json.loads((evidence/recovery.BETA_RECOVERY/'change-validation.json').read_bytes())
    raw = (evidence/METHOD_RECEIPT).read_bytes()
    require(sha256(raw).hexdigest() == first['inputs'].get('docs/evidence/'+METHOD_RECEIPT),
            'SDK method receipt differs from the original catalogue input')
    reference = json.loads(raw)
    require(reference['status'] == 'PASS' and reference['publication']['status'] == 'PASS'
            and reference['publication']['publication_revision'] == 794,
            'Expected the verified rev794 method receipt')
    return reference


def inputs(evidence=EVIDENCE):
    docs = evidence.parent
    raw = (evidence/METHODS).read_bytes()
    manifest = json.loads((evidence/METHODS).with_name('matrix.json').read_bytes())
    require(sha256(raw).hexdigest() == manifest['matrix_sha256'], 'SDK business index changed')
    spec, bundle = (api_index(json.loads((docs/name).read_bytes()))
                    for name in ('serve-openapi-v1.json', 'serve-openapi-bundle-v1.json'))
    require(spec == bundle, 'OpenAPI header or beta selectors differ')
    queue = json.loads((docs/'serve-master-goals-v2.json').read_bytes())['execution_queue']
    registered = json.loads((docs/queue['registration']).read_bytes())
    require(registered['status'] == 'PASS' and registered['publication']['status'] == 'PASS'
            and queue['registered_baseline'] == registered['publication']['publication_revision'],
            'Unconfirmed registration')
    return dict(business=raw.decode(), versions=sdk_index(evidence),
                reference=method_reference(evidence), declared=spec)


def summary(table):
    rows = list(csv.DictReader(io.StringIO(table)))
    uncovered = sorted({r['method']+' '+r['target'] for r in rows if r['method'] != 'GET'
                        and r['declaration'] != 'pending' and not int(r['observations'])})
    return dict(official_methods=len({(r['method'], r['path']) for r in rows if r['scope'] == 'official'}),
                extension_methods=len({(r['method'], r['path']) for r in rows if r['scope'] == 'extension'}),
                sdk_rows=len(rows), observations=sum(int(r['observations']) for r in rows),
                with_observations=sum(int(r['observations']) > 0 for r in rows),
                beta_rows=sum(r['target'].endswith(BETA) for r in rows),
                beta_observations=sum(int(r['observations']) for r in rows if r['target'].endswith(BETA)),
                single_attempt_only=sum(r['single_attempt_only'] == 'yes' for r in rows),
                declarations_by_sdk_row=Counter(r['declaration'] for r in rows),
                declared_non_get_without_observations=uncovered)


def select(table, *, method=None, path=None, sdk=None, scope=None, single_attempt_only=False):
    # Accept the SDK catalogue's /responses and the recovery log's /v1/responses.
    if path and not path.startswith('/v1/'):
        path = '/v1'+path
    reader = csv.DictReader(io.StringIO(table))
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=reader.fieldnames, lineterminator='\n')
    writer.writeheader()
    for row in reader:
        if single_attempt_only and row['single_attempt_only'] != 'yes':
            continue
        if all(want is None or row[key] == want for key, want in
               [('method', method), ('target', path), ('sdk', sdk), ('scope', scope)]):
            writer.writerow(row)
    return stream.getvalue()


def snapshot(evidence=EVIDENCE, *, table):
    """Regenerate a matching pair of detailed observations and SDK catalogue."""
    builders = {recovery.TOOL_REPLAY: recovery.with_tool_replay,
                recovery.responses.TABLE: recovery.with_response_streams,
                recovery.ITEM_READS: recovery.with_conversation_items,
                recovery.beta_delete.TABLE: recovery.with_beta_delete,
                recovery.recorded.TABLE: recovery.with_recorded_terminals,
                recovery.lost.TABLE: recovery.with_loss_reads}
    require(table in builders, 'Unknown SDK recovery snapshot')
    events = builders[table](evidence)
    require(events.encode() == (evidence/table/'matrix.csv').read_bytes(),
            'Published write recovery matrix changed')
    return events, join(observations=events, **inputs(evidence))


def build(evidence=EVIDENCE, *, table=recovery.TOOL_REPLAY):
    """Rebuild a named publication. The tool-replay verifier calls build() without a table."""
    return snapshot(evidence, table=table)[1]


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--check', action='store_true', help='Rebuild and verify both published tables')
    cli.add_argument('--summary', action='store_true')
    cli.add_argument('--method', type=str.upper)
    cli.add_argument('--sdk')
    cli.add_argument('--path', help='Exact template, with or without /v1. Keep ?beta=true when applicable.')
    cli.add_argument('--scope', choices=['official', 'extension'])
    cli.add_argument('--single-attempt-only', action='store_true',
                     help='Only methods with sender checks but no other recovery observations')
    args = cli.parse_args()
    filters = {key: getattr(args, key) for key in ('method', 'sdk', 'path', 'scope')}
    if args.check and (args.summary or args.single_attempt_only or any(value is not None for value in filters.values())):
        cli.error('--check applies to both complete tables')
    catalogue = build(table=recovery.CURRENT_TABLE)
    if args.check:
        require((EVIDENCE/recovery.CURRENT_TABLE/'sdk.csv').read_bytes() == catalogue.encode(),
                'Stale SDK recovery index')
    else:
        view = select(catalogue, single_attempt_only=args.single_attempt_only, **filters)
        if args.summary:
            print(json.dumps(summary(view), indent=2))
        else:
            print(view, end='')

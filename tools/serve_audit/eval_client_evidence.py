"""Bind strict Evals lifecycle and resumed SDK page observations to the issued programs."""
from collections import Counter, defaultdict
import csv
import gzip
import io
import json
import re
from urllib.parse import parse_qsl, urlsplit

from .eval_sdk_receipt import verify_actor
from .render_sdk_matrix import CATALOG, sha
from .sdk_business_evidence import Catalog
from .stored_audio_recovery import CLIENTS, digest, require


DIRECTORY = 'serve-eval-client-contract-20261207'
PARENT = 'serve-chat-media-source-errors-20261207'
SOURCE = 'serve-eval-score-range-20261207'
CAMPAIGN = 'eval-cursor-rollback'


def read(path):
    return json.loads(path.read_bytes())


def trace(row, seen, name):
    value = row.get(name)
    require(isinstance(value, str) and re.fullmatch(r'req-[0-9a-f]{32}', value)
            and value not in seen, 'duplicate or malformed SDK trace')
    seen.add(value)


def page_rows(page):
    data = page['data']
    require(page['object'] == 'list' and isinstance(data, list) and type(page['has_more']) is bool
            and page['first_id'] == (data[0]['id'] if data else '')
            and page['last_id'] == (data[-1]['id'] if data else '')
            and (data or not page['has_more']), 'invalid Evals cursor envelope')
    return data


def lifecycle(directory, wire, record, catalog, seen):
    counts = read(directory.parent / 'serve-scope-decision-20261120/decision.json')['counts']
    release = read(directory.parent / SOURCE / 'issued.json')['publication']
    device = record['tls']
    require(device['manifest'] == release['primary'] and device['engine'] == release['engine']
            and device['starts'] == 1 and device['protected'] == 20 and device['ports_free']
            and device['monitor_reaped'] and device['model_exit'] == 0 and device['samples'] > 0
            and device['lease_status'] == 'COMPLETED', 'wrong TLS device or lease')
    require(set(wire) == CLIENTS | {'independent-chat'}, 'missing TLS client')
    outcomes = defaultdict(Counter)
    for sdk in CLIENTS:
        rows = verify_actor(wire[sdk], sdk, catalog, counts)
        methods = set()
        for row in rows:
            trace(row, seen, 'trace')
            verb, path = catalog.match(row, client=sdk)
            methods.add((verb, path))
            outcomes[verb, path, sdk][row['status']] += 1
            body = row['reply']
            for resource in page_rows(body) if body.get('object') == 'list' else [body]:
                if resource.get('object') in ('eval', 'eval.run'):
                    require('metadata' in resource, 'missing Evals metadata')
                    metadata = resource['metadata']
                    require(metadata is None or (isinstance(metadata, dict) and
                            all(isinstance(v, str) for v in metadata.values())), 'invalid Evals metadata')
        require(len(methods) == 12, 'incomplete Evals lifecycle')
    chat, = wire['independent-chat']['requests']
    trace(chat, seen, 'trace')
    require(chat['method'] == 'POST' and chat['path'] == '/v1/chat/completions' and chat['status'] == 200
            and chat['reply']['choices'][0]['message']['content'].strip() == '42', 'independent TLS Chat failed')
    schema = record['schema']
    require(len(seen) == device['requests'] and schema['requests'] == len(seen) - 1
            and schema['schemas'] == {'operation': len(seen) - 1} and schema['methods'] == 12
            and schema['official_sha256'] == read(CATALOG)['official_openapi_sha256'],
            'wrong Evals OpenAPI qualification')
    return outcomes


def resumed(directory, phases, record, catalog, seen):
    issued = read(directory.parent / SOURCE / 'issued.json')
    devices = record['managed']
    require(devices['programs'] == {'primary': issued['publication']['engine'],
                                    'fallback': issued['automatic_fallback_native']}
            and len(set(devices['programs'].values())) == 2 and devices['physical_revision'] == issued['publication']['publication_revision']
            and devices['manifests'] == {k: issued['publication'][k] for k in ('primary', 'fallback')}
            and devices['starts'] == 2 and devices['generations'] == [1, 2] and devices['same_guardian']
            and devices['consumed'] and devices['fault'] == {'role': 'gateway', 'signal': 'SIGABRT'}
            and devices['normal_stop'] and devices['ports_free'] and devices['protected'] == 20
            and devices['monitor_reaped'] and devices['samples'] > 0 and devices['lease_status'] == 'COMPLETED',
            'wrong managed engine, fault or recovery')
    fixture = directory.parents[2] / 'tests/fixtures/eval_score_reader_records.json'
    require(sha(fixture) == read(directory.parent / SOURCE / 'strict-clients.json')['fixture_sha256'],
            'historical grading fixture differs')
    grades = read(fixture)
    upgrade = read(directory.parent / SOURCE / 'upgrade.json')
    eid, rid = upgrade['valid_eval_id'], upgrade['jobs']['first']['id']
    by_id = {r['id']: r for r in grades['runs']}
    items = [r for r in grades['output_items'] if r['run_id'] == rid]
    ids = [[upgrade['old_eval_id'], eid], [r['id'] for r in grades['runs']], [r['id'] for r in items]]
    defs = '/v1/evals'
    runs = f'{defs}/{eid}/runs'
    outputs = f'{runs}/{rid}/output_items'
    paths = [defs, runs, outputs]
    queries = [dict(limit='1', order='asc'), dict(limit='2', status='completed', order='asc'),
               dict(limit='2', order='asc')]
    outcomes = defaultdict(Counter)
    require(set(phases) == {'primary', 'fallback'} and all(set(v) == CLIENTS for v in phases.values())
            and set(devices['before']) == set(devices['after']) == CLIENTS,
            'missing recovery readers')
    count_before = len(seen)
    pids = set()
    for sdk in CLIENTS:
        left, right = (phases[k][sdk] for k in ('primary', 'fallback'))
        require(left['sdk'] == right['sdk'] == sdk
                and left['pid'] == devices['before'][sdk] == right['pid'] == devices['after'][sdk]
                and type(left['pid']) is int and left['pid'] > 0 and left['pid'] not in pids
                and left['phase'] == 'primary' and right['phase'] == 'fallback', 'reader process did not resume')
        pids.add(left['pid'])
        first, last = left['calls'], right['calls']
        require(len(first) == 3 and len(last) == (6 if sdk == 'python-3.55.1' else 5), 'wrong reader call count')
        for row in first + last:
            trace(row, seen, 'id')
        for j, (a, b) in enumerate(zip(first, last[:3], strict=True)):
            require(a['method'] == b['method'] == 'GET' and a['path'] == b['path'] == paths[j]
                    and a['status'] == b['status'] == 200, 'wrong resumed list endpoint')
            one, two = a['reply'], b['reply']
            require(sorted(parse_qsl(a['query'])) == sorted(queries[j].items())
                    and sorted(parse_qsl(b['query'])) == sorted(dict(queries[j], after=one['last_id']).items()),
                    'resumption lost original cursor or filters')
            combined = page_rows(one) + page_rows(two)
            require(one['has_more'] and not two['has_more'] and [v['id'] for v in combined] == ids[j],
                    'resumed list omitted or repeated a record')
            if j == 1:
                for run in combined:
                    old = by_id[run['id']]
                    require(urlsplit(run['report_url']).path == urlsplit(old['report_url']).path and
                            dict(run, report_url=old['report_url']) == old, 'historical run differs')
            if j == 2:
                require(combined == items, 'historical grades differ')
        detail, denied = last[3:5]
        require(detail['method'] == 'GET' and detail['status'] == 200 and detail['path'] == outputs + '/' + items[-1]['id']
                and detail['query'] == '' and detail['reply'] == items[-1], 'wrong recovered grade')
        require(denied['method'] == 'GET' and denied['path'] == runs + '/' + rid and denied['query'] == ''
                and denied['status'] == 404 and denied['reply']['error']['code'] == 'object_not_found',
                'wrong second-customer response')
        if len(last) == 6:
            chat = last[-1]
            require(chat['method'] == 'POST' and chat['path'] == '/v1/chat/completions' and chat['status'] == 200
                    and chat['reply']['choices'][0]['message']['content'].strip() == '42', 'fallback Chat failed')
        for row in last:
            verb, path = catalog.match(row, client=sdk)
            outcomes[verb, path, sdk][row['status']] += 1
    require(len(seen) - count_before == devices['requests'] == 49, 'wrong total recovery traces')
    return outcomes


def annotate(directory, original):
    record = read(directory / 'business.json')
    archive = directory / 'wire.json.gz'
    require(sha(archive) == record['wire_sha256'] and digest(original.encode()) == record['parent_matrix_sha256']
            and sha(directory / 'cpu.json') == record['cpu_sha256']
            and sha(directory.parent / SOURCE / 'issued.json') == record['issued_receipt_sha256'], 'changed source receipts')
    wire = json.loads(gzip.decompress(archive.read_bytes()))
    catalog = Catalog.published()
    seen = set()
    tls = lifecycle(directory, wire['tls'], record, catalog, seen)
    recovery = resumed(directory, wire['managed'], record, catalog, seen)
    require(len(seen) == record['total_new_sdk_http_requests']
            and record['total_model_starts'] == record['tls']['starts'] + record['managed']['starts'],
            'incorrect device campaign totals')
    rows = csv.DictReader(io.StringIO(original))
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=rows.fieldnames, lineterminator='\n')
    writer.writeheader()
    touched = set()
    recovered_pairs = 0
    for row in rows:
        key = row['method'], row['path'], row['sdk']
        for results, field, label in ((tls, 'typed_business_validation', 'strict-evals-tls'),
                                      (recovery, 'post_recovery_http', CAMPAIGN)):
            if key in results:
                require((field, key) not in touched and label not in row[field], 'duplicate Evals observation')
                touched.add((field, key))
                additions = [f'{label}/{code}={n}' for code, n in sorted(results[key].items())]
                row[field] = ' '.join(row[field].split() + additions)
        recovered_pairs += bool(row['post_recovery_http'])
        writer.writerow(row)
    require(len(tls) == 72 and len(recovery) == 31 and len(touched) == len(tls) + len(recovery),
            'missing Evals matrix cells')
    table = output.getvalue()
    return table, dict(matrix_sha256=digest(table.encode()), strict_eval_method_pairs=len(tls),
                       eval_cursor_campaign_pairs=len(recovery), post_recovery_http_pairs=recovered_pairs)

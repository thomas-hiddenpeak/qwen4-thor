"""Verify rev762 stored tool streams, cursor tails, SDK representations and the cumulative matrix."""
import argparse
import csv
import gzip
import io
import json
import lzma
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[2]
sys.path.insert(0, str(PROJECT))
from tools.serve_audit.replay_response_events import replay
from tools.serve_audit.response_event_matrix import changed_field, frames, verify_stream
from tools.serve_audit.sdk_error_evidence import checked_bytes, digest
from tools.serve_audit.speech_pressure_matrix import require
from tools.serve_audit.tool_event_evidence import retained_tools

PREVIOUS = HERE.parent / 'serve-mcp-audio-results-20261211'
ARCHIVED = HERE.parent / 'serve-response-tool-event-readers-20261209'
COMMANDS = {'response.shell_call_command.' + s for s in ('added', 'delta', 'done')}
FAILURE = 'response.mcp_call.failed'
STREAM = '?stream=true&include_obfuscation=false'
FULL = ('shell_full', 'mcp_full', 'mcp_legacy')


def read(path):
    return json.loads(path.read_bytes())


def original(case):
    spec = next(c for c in read(ARCHIVED / 'sources.json')['captures'] if c['name'] == case)
    return json.loads(gzip.decompress(checked_bytes(HERE.parent / spec['path'], spec['sha256'])))


def modern_mcp(events):
    # Only these published wire projections differ between these two SDK headers.
    for event in events:
        response = event.get('response', {})
        if response.get('prompt_cache_retention') == 'in-memory':
            response['prompt_cache_retention'] = 'in_memory'
        for item in [event.get('item', {}), *response.get('output', [])]:
            if item.get('type') == 'mcp_call' and isinstance(item.get('error'), str):
                item['error'] = json.loads(item['error'])
    return events


def native():
    device = read(HERE / 'device.json')
    publication = read(HERE.parent / 'serve-video-software-codecs-20261211/issued.json')['publication']
    packages = read(HERE.parent / 'serve-video-software-codecs-20261211/packages.json')['programs']
    require(device['revision'] == publication['publication_revision'] == 762 and
            device['primary_manifest_sha256'] == publication['primary'] and
            device['ingress_sha256'] == packages['primary']['witnesses']['light']['ingress_sha256'] and
            device['engine_sha256'] == publication['engine'] and device['registered_intent'] == 'STOPPED'
            and device['model_starts'] == 1 and device['generations'] == device['tool_executions'] == 0
            and device['all_ports_released'], 'Wrong program or lifecycle')
    lease = read(HERE / 'gpu-lease.json')
    require(lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0 and
            lease['compute_backend'] == 'nvml' and lease['nvml_session']['status'] == 'OK' and
            lease['nvml_session']['worker_reaped'] and lease['nvml_session']['completed_queries'] > 0,
            'Incomplete strict device lease')
    setup = read(HERE / 'setup-attempts.json')
    require([row['launcher_log_created'] for row in setup] == [False, True] and
            all(row['original_lease']['status'] == 'COMMAND_FAILED' and not row['ready'] and
                row['business_gets'] == 0 for row in setup), 'Setup failure history differs')
    shell = read(HERE.parent / 'serve-shell-history-20261126/business.json')
    mcp = read(HERE.parent / 'serve-mcp-error-sdk-20261127/business.json')
    ids = {'shell': shell['client']['response'], 'answer': shell['client']['follow'],
           'mcp': mcp['clients']['2.8.1']['id']}
    for name, rid in ids.items():
        row = device['records'][name]
        expected = mcp['original'] if name == 'mcp' else shell['records'][row['file']]
        require(row['id'] == rid and row['sha256'] == expected, 'Source object identity differs')
    bodies = json.loads(gzip.decompress(checked_bytes(HERE / 'http.json.gz', device['http_archive_sha256'])))
    routes = {'shell_full': ('shell', STREAM), 'shell_tail': ('shell', STREAM + '&starting_after=25'),
              'shell_resource': ('shell', ''), 'shell_foreign': ('shell', STREAM),
              'mcp_full': ('mcp', STREAM), 'mcp_legacy': ('mcp', STREAM),
              'mcp_tail': ('mcp', STREAM + '&starting_after=4'), 'mcp_resource': ('mcp', ''),
              'mcp_foreign': ('mcp', STREAM), 'answer': ('answer', '')}
    require(bodies.keys() == device['http'].keys() == routes.keys(), 'Missing native HTTP exchange')
    for label, (name, query) in routes.items():
        row, wire = device['http'][label], bodies[label].encode()
        foreign = label.endswith('_foreign')
        media = 'text/event-stream' if query and not foreign else 'application/json'
        require(row['method'] == 'GET' and row['path'] == '/v1/responses/' + ids[name] + query and
                row['principal'] == ('beta' if foreign else 'alpha') and row['status'] == (404 if foreign else 200)
                and row['client_version'] == ('2.8.1' if label == 'mcp_legacy' else '3.55.1')
                and {v.strip().lower() for v in row['vary'].split(',')} ==
                    {'x-stainless-lang', 'x-stainless-package-version'}
                and row['media'] == media and row['bytes'] == len(wire) and digest(wire) == row['sha256'],
                f'{label}: native HTTP metadata or entity changed')
        if foreign:
            require(json.loads(wire)['error']['code'] == 'object_not_found', 'Foreign resource exposed')
    cases = {k: ('wire', bodies[k].encode(), frames(bodies[k].encode())) for k in FULL}
    historical = original('local_command')
    for event in historical:
        event.pop('obfuscation', None)
    require(cases['shell_full'][2] == historical and cases['mcp_legacy'][2] == original('mcp_failure')
            and cases['mcp_full'][2] == modern_mcp(original('mcp_failure')),
            'Retained event fields, original order or SDK projection changed')
    retained_tools({'local_command': cases['shell_full'], 'mcp_failure': cases['mcp_full']})
    for name, sequence in (('shell', 25), ('mcp', 4)):
        events = cases[name + '_full'][2]
        require(verify_stream(events) == ids[name] and
                frames(bodies[name + '_tail'].encode()) == events[sequence + 1:] and
                json.loads(bodies[name + '_resource']) == events[-1]['response'],
                f'{name}: resumed or final stored resource differs')
    answer = json.loads(bodies['answer'])
    content = [p['text'] for item in answer['output'] if item['type'] == 'message'
               for p in item['content'] if p['type'] == 'output_text']
    require(answer['id'] == ids['answer'] and answer['previous_response_id'] == ids['shell'] and
            json.loads(''.join(content)) == {'architecture': shell['client']['answer']},
            'Historical tool-result continuation differs')
    return cases


def matrix(cases, observations):
    previous = read(PREVIOUS / 'stream-events.json')
    old = checked_bytes(PREVIOUS / 'stream-events.csv', previous['matrix_sha256'])
    table = csv.DictReader(io.StringIO(old.decode()))
    rows = {(r['event'], r['sdk']): r for r in table}
    sdks = set(previous['summary']['official_sdk_versions'])
    tags = {tag for tag, _ in rows}
    require(rows.keys() == {(tag, sdk) for sdk in sdks for tag in tags} and
            set(observations) == sdks and len(rows) == 354, 'Incomplete baseline')
    stock_frames = compatible_frames = 0
    for sdk, actor in observations.items():
        require(actor['sdk'] == sdk and actor['cases'].keys() == cases.keys(), 'Incomplete SDK cases')
        modes = ['cases', 'compatible_reader'] if sdk.startswith('python-') else ['cases']
        for mode in modes:
            for name, (_, _, expected) in cases.items():
                observed = actor[mode][name]
                require(observed['error'] is None, 'Reader failed to reach the terminal')
                for sent, entry in zip(expected, observed['events'], strict=True):
                    tag = sent['type']
                    require(changed_field(sent, entry['value']) is None, f'{sdk}/{mode}: {tag} field changed')
                    row = rows[tag, sdk]
                    field = 'wire_cases' if mode == 'cases' else 'compatible_reader_cases'
                    label = 'rev762_' + name
                    row[field] = ' '.join(sorted(set(row[field].split()) | {label}))
                    if mode == 'compatible_reader':
                        require(tag in entry['declared_tags'], 'Compatibility reader lost a typed event')
                        compatible_frames += 1
                        continue
                    stock_frames += 1
                    if sdk.startswith('node-'):
                        outcome = 'js_object'
                    else:
                        fallback = sdk in ('python-2.8.1', 'python-2.33.0') and tag in COMMANDS
                        require((tag not in entry['declared_tags']) == fallback, 'Unexpected SDK event typing')
                        outcome = 'fallback_model' if fallback else 'declared_model'
                    row['reader_outcomes'] = ' '.join(sorted((set(row['reader_outcomes'].split()) -
                                                            {'no_capture'}) | {outcome}))
    current = {tag for (tag, _), row in rows.items() if row['wire_cases']}
    retained = {tag for (tag, _), row in rows.items() if row['sdk_capture_cases'] or row['journal_cases']}
    output = io.StringIO(newline='')
    writer = csv.DictWriter(output, fieldnames=table.fieldnames, lineterminator='\n')
    writer.writeheader()
    writer.writerows(rows.values())
    missing = sorted(tags - current - retained)
    require(len(current) == 49 and not retained - current and missing == previous['summary']['remaining_types']
            and set(previous['summary']['retained_only_types']) == COMMANDS | {FAILURE},
            'Unexpected change of event evidence scope')
    summary = dict(previous_wire_types=previous['summary']['wire_types'], wire_types=len(current),
                   declared_types=len(tags), missing_types=missing, sdk_rows=len(rows),
                   new_direct_wire_types=sorted(COMMANDS | {FAILURE}), native_gets=10,
                   stock_sdk_frames=stock_frames, compatible_sdk_frames=compatible_frames,
                   stock_sdk_replays=len(sdks)*len(cases), compatible_sdk_replays=4*len(cases))
    return output.getvalue().encode(), summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--write', action='store_true', help='Write the cumulative matrix and summary')
    parser.add_argument('--sdk-plan', type=Path, help='Repeat the CPU SDK exchanges')
    args = parser.parse_args()
    cases = native()
    data = json.loads(lzma.decompress((HERE / 'sdk-events.json.xz').read_bytes()))
    if args.sdk_plan:
        require(replay(cases, tuple(data), read(args.sdk_plan), compatible_cases=FULL) == data,
                'SDK replay differs')
    raw, summary = matrix(cases, data)
    types = read(HERE / 'typescript.json')
    require(types['reader_sha256'] == digest((PROJECT / 'tools/serve_responses/stream_client.d.mts').read_bytes())
            and types['consumer_sha256'] == digest((HERE / 'commands.mts').read_bytes())
            and types['compiler'] == 'Version 5.9.3' and types['http_requests'] == 2
            and set(types['sdks']) == {'node-6.34.0', 'node-7.47.0'}, 'TypeScript evidence differs')
    expected = [[e['type'], e['sequence_number'], e['output_index'], e['command_index'],
                 e.get('command', e.get('delta'))] for e in cases['shell_full'][2] if e['type'] in COMMANDS]
    for sdk, item in types['sdks'].items():
        require(set(item['stock_missing']) == (COMMANDS if sdk == 'node-6.34.0' else set()) and
                item['strict_pass'] and item['command_events'] == expected, 'Compiled consumer differs')
    summary['compiled_consumer_replays'] = types['http_requests']
    if args.write:
        (HERE / 'matrix.csv').write_bytes(raw)
        (HERE / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n')
    else:
        require(raw == (HERE / 'matrix.csv').read_bytes() and summary == read(HERE / 'summary.json'),
                'Published matrix differs from verified exchanges')
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == '__main__':
    main()

"""Verify the retained native optional MCP failure, same-model Chat and public SDK matrix."""
import argparse
import csv
import gzip
import io
import json
from pathlib import Path

from tools.serve_audit import response_event_matrix as events
from tools.serve_audit import tool_event_evidence as tools
from tools.serve_audit.sdk_error_evidence import checked_bytes, digest
from tools.serve_audit.speech_pressure_matrix import require


def read_json_bytes(path, expected):
    return json.loads(checked_bytes(path, expected))


def read_gzip_json(path, expected):
    return json.loads(gzip.decompress(checked_bytes(path, expected)))


def read_role(folder, role, data, record):
    key = 'optional_mcp_list_' + role
    require(record['sse_gzip'] == key + '.sse.gz', 'Unexpected wire filename')
    raw = gzip.decompress(checked_bytes(folder / record['sse_gzip'], record['sse_gzip_sha256']))
    require(digest(raw) == record['sse_sha256'], 'Native stream digest differs')
    wire = events.frames(raw)
    uid = events.verify_stream(wire)
    require(uid == record['response_id'] and len(wire) == record['frames'], 'Native stream identity differs')
    stored_raw = data['stored_response_wire'].encode()
    chat_raw = data['after_chat_wire'].encode()
    require(digest(stored_raw) == record['stored_sha256'] and digest(chat_raw) == record['chat_sha256'],
            'Stored reply or independent Chat differs')
    stored, chat = json.loads(stored_raw), json.loads(chat_raw)
    calls = data['http']
    require([(r['method'], r['path'], r['status']) for r in calls] ==
            [('POST', '/v1/responses', 200), ('GET', '/v1/responses/' + uid, 200),
             ('POST', '/v1/chat/completions', 200)] and len({r['trace'] for r in calls}) == 3,
            'Request sequence differs')
    failed = [e for e in wire if e['type'] == 'response.mcp_list_tools.failed']
    require(len(failed) == 1 and wire[-1]['type'] == 'response.completed', 'Missing catalog failure or terminal')
    item = wire[-1]['response']['output'][failed[0]['output_index']]
    require(stored['output'][failed[0]['output_index']] == item and stored['id'] == uid and
            stored['status'] == 'completed' and item['type'] == 'mcp_list_tools' and
            item['id'] == failed[0]['item_id'] and item['tools'] == [] and
            item['server_label'] == data['request']['tools'][0]['server_label'] and
            item['error'] and item['error'] == record['lookup_error'] and
            not any(o['type'] == 'mcp_call' for o in stored['output']), 'Optional MCP outcome differs')
    text = ''.join(v['text'] for o in stored['output'] if o['type'] == 'message'
                   for v in o['content'] if v['type'] == 'output_text').strip()
    require(text == record['response_answer'] == '42' and
            chat['choices'][0]['message']['content'].strip() == record['subsequent_chat'] == '42' and
            record['service_generation'] == record['lookup_failures'] == 1 and record['tool_executions'] == 0,
            'Business response or model generation differs')
    return key, ('wire', raw, wire)


def verify(root, folder):
    receipt = json.loads((folder / 'business.json').read_bytes())
    bodies = read_gzip_json(folder / 'managed-bodies.json.gz', receipt['bodies_sha256'])
    roles = receipt['roles']
    require(set(bodies) == set(roles) == {'primary', 'fallback'} and
            len({v['manifest'] for v in roles.values()}) == len({v['engine'] for v in roles.values()}) == 2 and
            receipt['model_starts'] == 2 and receipt['model_requests'] == 4 and receipt['http_requests'] == 6 and
            receipt['monitor_reaped'] and receipt['owned_processes_reaped'] and receipt['ports_released'],
            'Incomplete two-program business receipt')
    live = dict(read_role(folder, role, bodies[role], record) for role,record in roles.items())
    base = root / 'docs/evidence' / events.DIRECTORY
    sources = root / 'docs/evidence' / tools.DIRECTORY
    first = json.loads((base / 'receipt.json').read_bytes())
    second = json.loads((sources / 'receipt.json').read_bytes())
    one = read_json_bytes(base / 'sources.json', first['sources_sha256'])
    two = read_json_bytes(sources / 'sources.json', second['sources_sha256'])
    tags, ancestor = events.load_corpus(root, one)
    more_tags, richer = events.load_corpus(root, two)
    old_obs = read_gzip_json(base / 'sdk-observations.json.gz', first['observations_sha256'])
    tool_obs = read_gzip_json(sources / 'observations.json.gz', second['observations_sha256'])
    table, summary = tools.joined(root, tool_obs)
    require(summary == second['summary'] and tags == more_tags and one['sdk_versions'] == two['sdk_versions'] and
            checked_bytes(sources / 'matrix.csv', receipt['earlier_retained_matrix_sha256']) == table.encode(),
            'Earlier SDK matrix differs')
    compat = {(r['event'], r['sdk']): set(r['compatible_reader_cases'].split())
              for r in csv.DictReader(io.StringIO(table))}
    observed = read_gzip_json(folder / 'sdk-observations.json.gz', receipt['sdk_observations_sha256'])
    std, opt = 0, 0
    for sdk in one['sdk_versions']:
        new = observed[sdk]
        require(new['sdk'] == sdk and set(new['cases']) == set(live), 'Missing native SDK capture')
        std += len(new['cases'])
        old_obs[sdk]['cases'].update(tool_obs[sdk]['cases'])
        old_obs[sdk]['cases'].update(new['cases'])
        if not sdk.startswith('python-'):
            continue
        require(sorted(tags) == new['declared_events'] and set(new['compatible_reader']) == set(live),
                'Incorrect compatible reader catalog')
        for name, results in new['compatible_reader'].items():
            opt += 1
            expected = live[name][2]
            require(not results['error'] and len(expected) == len(results['events']), 'Compatible reader ended early')
            for sent, got in zip(expected, results['events'], strict=True):
                require(sent['type'] in got['declared_tags'] and events.changed_field(sent, got['value']) is None,
                        'Compatible reader lost an event type or transmitted field')
                compat[(sent['type'], sdk)].add(name)
    previous_types = {e['type'] for group in (ancestor, richer) for _, _, original in group.values() for e in original}
    new_types = {e['type'] for _, _, original in live.values() for e in original} - previous_types
    require('response.mcp_list_tools.failed' in new_types and
            sorted(new_types) == receipt['new_event_types'] and
            sorted(set(tags) - previous_types - new_types) == receipt['remaining_events'] and
            receipt['new_stock_http'] == std == 12 and receipt['new_compatible_http'] == opt == 8,
            'Event coverage or HTTP count differs')
    matrix, counts = events.render(tags, {**ancestor, **richer, **live}, one['sdk_versions'], old_obs)
    rows = csv.DictReader(io.StringIO(matrix))
    output = io.StringIO(newline='')
    writer = csv.DictWriter(output, fieldnames=[*rows.fieldnames, 'compatible_reader_cases'], lineterminator='\n')
    writer.writeheader()
    for row in rows:
        writer.writerow({**row, 'compatible_reader_cases': ' '.join(sorted(compat[row['event'], row['sdk']]))})
    require(checked_bytes(folder / 'matrix.csv', receipt['matrix_sha256']) == output.getvalue().encode() and
            counts == receipt['cumulative'], 'Published SDK event matrix differs')
    return counts


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument('--folder', type=Path)
    args = parser.parse_args()
    dest = args.folder or args.root / 'docs/evidence/serve-optional-mcp-isolation-20261209'
    print(json.dumps(verify(args.root, dest), indent=2))

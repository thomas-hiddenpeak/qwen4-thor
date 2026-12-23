"""Check the real Responses tool round and stored output from both service packages."""
import argparse
import gzip
import json
from pathlib import Path

from tools.serve_audit.response_event_matrix import changed_field, frames, verify_stream
from tools.serve_audit.sdk_error_evidence import digest
from tools.serve_audit.speech_pressure_matrix import require

ROOT = Path(__file__).resolve().parents[2]
DIRECTORY = 'serve-responses-terminal-readers-20261209'


def verify(folder, distribution):
    proof = json.loads((folder / 'business.json').read_bytes())
    raw = (folder / proof['exchanges']).read_bytes()
    require(digest(raw) == proof['exchanges_sha256'], 'Native exchange archive changed')
    wire = json.loads(gzip.decompress(raw))
    require(set(wire) == set(proof['roles']) == set(distribution['roles']) == {'primary', 'fallback'},
            'Missing primary or independent fallback')
    require(proof['model_starts'] == 2 and proof['model_requests'] == 4 and proof['http_requests'] == 6
            and proof['final_sample_had_no_processes'] and proof['monitor_reaped'], 'Incomplete execution')
    require(proof['source_commit'] == distribution['source'], 'Different client source')
    all_ids = set()
    for role, data in wire.items():
        observed, sealed = proof['roles'][role], distribution['roles'][role]
        require(observed['manifest'] == sealed['manifest'] and observed['parent'] == sealed['parent']
                and observed['native_program'] == sealed['binary'], 'Package identity changed')
        require({k: digest(v.encode()) for k, v in data.items()} == observed['body_sha256'],
                'A request, SDK result or original response changed')
        calls = json.loads(data['exchanges.json'])
        ask, follow = (json.loads(data[n + '-request.json']) for n in ('python', 'node'))
        initial, final = (frames(data[n].encode()) for n in ('python-1.body', 'node.body'))
        ids = [verify_stream(initial), verify_stream(final)]
        require(ids == observed['response_ids'] and len(set(ids)) == 2, 'Wrong response IDs')
        require([len(initial), len(final)] == observed['sse_frames'], 'Incomplete SSE')
        for n, events in [('python', initial), ('node', final)]:
            require(events[-1]['type'] == 'response.completed' and changed_field(
                events[-1]['response'], json.loads(data[n + '-terminal.json'])) is None,
                'The installed reader changed a terminal')
        function, = [x for x in initial[-1]['response']['output'] if x['type'] == 'function_call']
        supplied, = follow['input']
        require(observed['executions'] == 1 and function['name'] == observed['function']
                == ask['tool_choice']['name'] and json.loads(function['arguments']) == {},
                'Expected one completed project lookup')
        require(function['status'] == 'completed' and supplied['type'] == 'function_call_output'
                and supplied['call_id'] == function['call_id'] == observed['call_id']
                and follow['previous_response_id'] == final[-1]['response']['previous_response_id'] == ids[0],
                'Tool output does not belong to the preceding request')
        body = json.loads(data['python-2.body'])
        answer = ''.join(p['text'] for item in body['output'] if item['type'] == 'message'
                         for p in item['content'] if p['type'] == 'output_text')
        require(body['status'] == 'completed' and body['id'] == ids[1]
                and body['output'] == final[-1]['response']['output'], 'Stored result changed')
        require(json.loads(answer) == json.loads(supplied['output']) ==
                {'publication_revision': proof['physical_revision_at_test']}, 'Model changed the tool fact')
        require([(c['method'], c['path'], c['status']) for c in calls] ==
                [('POST', '/v1/responses', 200), ('POST', '/v1/responses', 200),
                 ('GET', '/v1/responses/' + ids[1], 200)], 'Extra request or missing GET')
        traces = [c['trace'] for c in calls]
        require(traces == observed['request_ids'] and len(set(traces)) == 3, 'Invalid request IDs')
        all_ids.update(traces)
        require(all(observed['cleanup'][k] for k in ('normal_stop', 'owned_processes_gone', 'ports_free')),
                'Incomplete cleanup')
    require(len(all_ids) == 6, 'Request IDs reused across services')
    return proof


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--evidence', type=Path, default=ROOT / 'docs/evidence' / DIRECTORY)
    parser.add_argument('--distribution', type=Path)
    args = parser.parse_args()
    source = args.distribution or args.evidence / 'distribution.json'
    proof = verify(args.evidence, json.loads(source.read_bytes()))
    print('Verified', proof['http_requests'], 'native HTTP requests on', proof['model_starts'], 'model starts')

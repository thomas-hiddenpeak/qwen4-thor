"""Mutate a copy of a captured Responses record, use in-memory SDK transports only."""
import gzip
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent


def scenarios(record):
    captures = json.loads(gzip.decompress(record.read_bytes()))
    raw = captures['fault']['wire']
    failed = json.loads(raw['interrupted.wire'])
    error = failed['error']
    saved = json.loads(captures['finish']['wire']['completed.wire'])
    values = dict(original=failed, quota=dict(failed, error=dict(error, type='client_tpm_exhausted',
                  code='rate_limit_exceeded')), provider=dict(failed, error=dict(code='image_file_not_found',
                  message='Not found')), cancelled=dict(failed, status='cancelled', error=None),
                  prompt=dict(saved, status='incomplete', completed_at=None, output=[], incomplete_details={}),
                  filtered=dict(saved, status='incomplete', completed_at=None, output=[],
                                incomplete_details={'reason': 'content_filter'}))
    values['healthy'] = saved
    valid = set(values)
    values['stripped'] = {k: v for k, v in failed.items()
                          if k not in ('error', 'completed_at', 'incomplete_details')}
    values.update(private=dict(failed, error=dict(error, code=error['type'])),
                  absent={k: v for k, v in failed.items() if k != 'error'},
                  null=dict(failed, error=None), wrong_status=dict(failed, status='cancelled'),
                  timestamp=dict(failed, completed_at=failed['created_at']),
                  mixed=dict(failed, incomplete_details=dict(reason='max_output_tokens')),
                  message=dict(failed, error={k: v for k, v in error.items() if k != 'message'}),
                  malformed_type=dict(failed, error=dict(error, type='')),
                  wrong_reason=dict(values['filtered'], incomplete_details=dict(reason='length')),
                  missing_details=dict(values['filtered'], incomplete_details=None))
    rows = {}
    for name, value in values.items():
        if name == 'healthy':
            body = dict(json.loads(captures['finish']['wire']['beta-request.json']), stream=True)
            created = json.loads(captures['finish']['wire']['beta.wire'])
        else:
            body = dict(json.loads(raw['alpha-request.json']), stream=True)
            created = json.loads(raw['alpha.wire'])
        begin = dict(type='response.created', sequence_number=0, response=dict(created, id=value['id']))
        final = dict(type='response.' + value['status'], sequence_number=1, response=value)
        for mode in ('json', 'sse', 'lookup'):
            if mode == 'sse' and name == 'healthy':
                continue  # The device captured the complete resource, not its output events.
            if mode == 'sse' and value['status'] == 'cancelled':
                continue  # Cancellation is a stored status, not a terminal SSE event.
            events = [begin, final] if mode == 'sse' else [begin] if mode == 'lookup' else []
            wire = ''.join('event: ' + ev['type'] + '\ndata: ' + json.dumps(ev) + '\n\n' for ev in events)
            rows[mode + '-' + name] = dict(mode=mode, stream=wire + 'data: [DONE]\n\n',
                                           request=body, saved=value, expect=name in valid)
    return rows


def main(client, config, record, output):
    cases = scenarios(record)
    data = json.dumps(cases).encode()

    def run(entry):
        name, path = entry
        if name.startswith('node'):
            cmd = [config['node'], HERE/'responses_node.mjs', path, client/'stream_client.mjs']
        else:
            cmd = [path, '-IB', HERE/'responses_python.py', client/'stream_client.py']
        result = json.loads(subprocess.check_output(cmd, input=data, timeout=60))
        assert result['version'] == name.split('-', 1)[1]
        return name, result['cases']

    with ThreadPoolExecutor(4) as pool:
        rows = dict(pool.map(run, sorted(config['sdks'].items())))
    output.write_text(json.dumps(rows, indent=2) + '\n')
    for version, results in rows.items():
        mistakes = [key for key, result in results.items()
                    if result['ok'] != cases[key.removeprefix('sync-').removeprefix('async-')]['expect']]
        print(version, len(results), len(mistakes), mistakes[:2])


if __name__ == '__main__':
    main(Path(sys.argv[1]), json.loads(Path(sys.argv[2]).read_bytes()), Path(sys.argv[3]), Path(sys.argv[4]))

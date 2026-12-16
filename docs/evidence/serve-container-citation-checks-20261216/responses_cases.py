"""Replay L2 responses on the six local SDK versions without live network access."""
import gzip
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent


def scenarios(record):
    """Change matching references everywhere, preserving stream consistency."""
    from copy import deepcopy
    raw = json.loads(gzip.decompress(record.read_bytes()))['wire']
    rows = {}
    for label in ('direct', 'program'):
        stored = json.loads(raw[label + '-stored.wire'])
        body = json.loads(raw[label + '.json'])
        events = [json.loads(line[5:]) for line in raw[label + '.wire'].splitlines()
                  if line.startswith('data:') and line[5:].strip() != '[DONE]']
        other = json.loads(raw[('program' if label == 'direct' else 'direct') + '-stored.wire'])
        owner = next(x['environment']['container_id'] for x in other['output'] if x['type'] == 'shell_call')
        old = stored['output'][-1]['content'][0]['annotations'][0]
        changes = dict(clean={}, filename=dict(filename='unrelated.txt'), wrong_owner=dict(container_id=owner),
                       moved=dict(start_index=1), truncated=dict(end_index=old['end_index'] - 1),
                       bad_file_id=dict(file_id='../other'), path=dict(filename='../' + old['filename']),
                       newline=dict(container_id=old['container_id'] + '\n'))
        for name, change in changes.items():
            def replace(value):
                if isinstance(value, list):
                    return [replace(v) for v in value]
                if isinstance(value, dict):
                    if value.get('type') == 'container_file_citation':
                        assert value == old
                        return dict(value, **change)
                    return {k: replace(v) for k, v in value.items()}
                return value
            saved, live = replace(stored), replace(events)
            assert saved['output'] == live[-1]['response']['output']
            for mode in ('json', 'legacy', 'sse', 'lookup'):
                items = live if mode == 'sse' else live[:1] if mode == 'lookup' else []
                wire = ''.join('event: ' + ev['type'] + '\ndata: ' + json.dumps(ev) + '\n\n' for ev in items)
                rows[label + '-' + mode + '-' + name] = dict(mode=mode, stream=wire + 'data: [DONE]\n\n',
                                                             request=body, saved=deepcopy(saved), expect=not change)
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

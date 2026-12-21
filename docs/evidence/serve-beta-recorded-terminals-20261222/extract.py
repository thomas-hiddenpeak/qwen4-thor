"""Extract just the public failed-event journal from the two pinned local captures."""
from hashlib import sha256
import json
from pathlib import Path
import sys


def extract(root, private_record, get):
    evidence = root / 'docs/evidence'
    sources = json.loads((evidence / 'serve-responses-search-stream-sdk-20261128'
                          / 'terminal-clients.json').read_bytes())['sources']['failed']
    data = private_record.read_bytes()
    wire = get.read_bytes()
    assert sha256(data).hexdigest() == sources['object']
    assert sha256(wire).hexdigest() == sources['http_get']
    record = json.loads(data)['record']['data']
    events = record['events']
    assert record['events_retained'] and len(events) == 10
    assert events[-1]['response'] == json.loads(wire)
    assert [e['sequence_number'] for e in events] == list(range(10))
    assert events[-1]['type'] == 'response.failed'
    # Recreate the public SDK arguments only. Never export the private record,
    # original command, cancellation metadata, owner or history.
    request = dict(model='qwen3.8-flash-next', store=True, stream=True, temperature=0,
                   reasoning=dict(effort='none'), max_output_tokens=384,
                   input='Write the integers from 1 through 300, one integer per line.')
    assert all(record['request'][key] == v for key, v in request.items())
    result = json.dumps(dict(request=request, events=events), ensure_ascii=False, indent=2)
    for key in ('request_id', 'cancel_token'):
        assert key not in result and record['request'][key] not in result
    return result + '\n'


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Run with assertions enabled')
    record, get, path = map(Path, sys.argv[1:])
    result = extract(Path.cwd(), record, get)
    with path.open('x', encoding='utf-8') as out:
        out.write(result)

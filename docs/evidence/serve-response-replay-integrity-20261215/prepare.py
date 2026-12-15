"""Construct isolated read fixtures from recorded native responses."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tarfile


def fixtures(root):
    previous = root / 'docs/evidence/serve-responses-lifecycle-20261215'
    sys.path.insert(0, str(previous))
    import replay
    archived = list(replay.sources())
    programs = previous.parent / 'serve-programmatic-business-20261113/original.tar.gz'
    with tarfile.open(programs) as ar:
        for source in ('custom', 'custom-answer'):
            raw = ar.extractfile(source + '.wire').read().decode()
            request = json.load(ar.extractfile(source + '.request.json'))['request']
            archived.append(('program-' + source, request, raw, None))
    rows = {}
    digests = {}
    for name, request, raw, saved in archived:
        events = [json.loads(t[6:]) for t in raw.splitlines() if t.startswith('data: {')]
        resource = deepcopy(events[-1]['response']) if saved is None else json.loads(saved)
        assert resource == events[-1]['response']
        assert [e['sequence_number'] for e in events] == list(range(len(events)))
        rows[name] = dict(response=resource, history=[], events=events, request=request)
        digests[name] = dict(wire=sha256(raw.encode()).hexdigest(), independent_get=saved is not None)
    for name, source in [('argument-change', 'namespace-function'),
                         ('item-change', 'program-custom'), ('foreign-progress', 'primary')]:
        bad = rows[name] = deepcopy(rows[source])
        rid = 'resp_' + sha256(name.encode()).hexdigest()[:32]
        bad['response']['id'] = rid
        events = bad['events']
        for row in events:
            if 'response' in row:
                row['response']['id'] = rid
        if name == 'argument-change':
            event = next(r for r in events if r['type'] == 'response.function_call_arguments.done')
            event['arguments'] = '{"doc":"OTHER"}'
        elif name == 'item-change':
            events[-1]['response']['output'][1]['input'] = 'OTHER'
        else:
            events[0]['response']['id'] = 'resp_wrong'
    return rows, digests


def prepare(work, directory):
    rows, digests = fixtures(work.parents[1])
    directory.mkdir(mode=0o700)
    lines = ''.join(json.dumps(value, ensure_ascii=False) + '\n' for value in rows.values())
    ids = subprocess.check_output([work / 'seed', directory / 'objects'], input=lines.encode(), timeout=35)
    assert ids.decode().splitlines() == [row['response']['id'] for row in rows.values()]
    cases = {}
    for key, row in rows.items():
        final = row['response']
        cases[key] = dict(id=final['id'], status=final['status'], count=len(row['events']),
                          kinds=[o['type'] for o in final['output']], original=key in digests)
    (directory / 'cases.json').write_text(json.dumps(cases))
    (directory / 'sources.json').write_text(json.dumps(digests, indent=2) + '\n')
    print('isolated response records', len(rows), 'original SSEs', len(digests))


if __name__ == '__main__':
    prepare(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())

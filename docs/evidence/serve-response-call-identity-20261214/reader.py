import asyncio
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from cases import cases, ROOT


def read(directory, mode):
    spec = importlib.util.spec_from_file_location('reader', directory / 'stream_client.py')
    api = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(api)
    rows = cases()

    async def iterator(events):
        for event in events:
            yield event

    async def test(asynchronous):
        verdicts = {}
        for name, row in rows.items():
            item, events = row['resource'], row['events']
            cursor = api.ResponseStreamCursor(item['id'], row['start'])
            calls = []
            def get(identifier):
                calls.append(identifier)
                return item
            async def retrieve(identifier):
                return get(identifier)
            options = {} if mode == 'installed' else dict(request=row['request'])
            try:
                if not events and not asynchronous and mode != 'installed':
                    result = api.read_response_resource(item, **options)
                elif asynchronous:
                    result = await api.read_response_terminal_async(iterator(events), cursor=cursor,
                        retrieve_stored=retrieve, **options)
                else:
                    result = api.read_response_terminal(events, cursor=cursor, retrieve_stored=get, **options)
            except api.ResponseStreamProtocolError as error:
                assert error.response_id == item['id'], name
                verdicts[name] = False
            else:
                assert result is item, name
                verdicts[name] = True
            if mode != 'after':
                continue
            assert verdicts[name] == row['valid'], (name, verdicts[name])
            if not events:
                assert calls == ([item['id']] if asynchronous else [])
            elif not row['lookup']:
                assert not calls
            elif row['valid']:
                assert calls == [item['id']]
            if events and not row['valid']:
                assert cursor.sequence_number < events[-1]['sequence_number'], name
            if events and row['valid'] and not row['lookup']:
                assert cursor.sequence_number == events[-1]['sequence_number']
        return verdicts

    verdicts = asyncio.run(test(False))
    assert asyncio.run(test(True)) == verdicts
    if mode == 'after':
        for row in rows.values():
            if 'wire' not in row:
                continue
            item, events, request = row['resource'], row['events'], row['request']
            for index in range(len(events)):
                def interrupted():
                    yield from events[:index]
                    raise ConnectionError()
                cursor = api.ResponseStreamCursor(item['id'])
                try:
                    api.read_response_terminal(interrupted(), cursor=cursor, request=request)
                except ConnectionError:
                    pass
                else:
                    raise AssertionError(index)
                start = 0 if cursor.sequence_number is None else cursor.sequence_number + 1
                saved = api.ResponseStreamCursor(item['id'], cursor.sequence_number, saw_output=cursor.saw_output)
                assert api.read_response_terminal(events[start:], cursor=saved, request=request) is item
                assert saved.sequence_number == len(events)-1
                prior = api.ResponseStreamCursor(item['id'], index-1 if index else None)
                assert api.read_response_terminal(events[index:], cursor=prior, request=request) is item
                calls = []
                def fetch(identifier):
                    calls.append(identifier)
                    return item
                assert api.read_response_terminal(events[:index], response_id=item['id'],
                                                  retrieve_stored=fetch, request=request) is item
                assert calls == [item['id']]
    node = json.loads(subprocess.check_output(['node', HERE / 'reader.mjs', directory, mode],
        input=json.dumps(rows).encode(), timeout=20))
    assert node == verdicts
    return verdicts


def baseline():
    files = json.loads((HERE.parent / 'serve-observer-mov-release-20261213/registration/packages.json').read_bytes())
    source = ROOT / 'tools/serve_responses'
    verdicts = read(source, 'before')
    digests = {}
    for role in ('primary', 'fallback'):
        entry = files[role]
        package = Path(entry['package'])
        assert sha256((package / 'manifest.json').read_bytes()).hexdigest() == entry['manifest_sha256']
        clients = package / 'engine/clients'
        paths = ('tools/serve_responses/stream_client.py', 'tools/serve_responses/stream_client.mjs')
        digests[role] = {p: sha256((clients / p).read_bytes()).hexdigest() for p in paths}
        assert all(digests[role][p] == entry['client_files'][p] for p in paths)
        assert read(clients / 'tools/serve_responses', 'installed') == verdicts
    return dict(readers=digests, verdicts=verdicts)


if __name__ == '__main__':
    result = baseline() if sys.argv[1:] == ['--baseline'] else read(ROOT / 'tools/serve_responses', 'after')
    print(json.dumps(result, indent=2))

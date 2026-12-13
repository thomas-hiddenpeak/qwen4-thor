"""Check the Python sync/async SDK reader surface, direct resources, and stored lookup."""
import asyncio
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
from cases import cases


def read(directory, current):
    spec = importlib.util.spec_from_file_location('reader', directory / 'stream_client.py')
    api = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(api)
    rows = cases()

    async def iterator(events):
        for event in events:
            yield event

    async def run(asynchronous):
        results = {}
        for name, row in rows.items():
            events, item = row['events'], row['resource']
            cursor = api.ResponseStreamCursor(item['id'])
            calls = []
            def get(identifier):
                calls.append(identifier)
                return item
            async def retrieve(identifier):
                return get(identifier)
            options = dict(request=row['request']) if current else {}
            try:
                if asynchronous:
                    result = await api.read_response_terminal_async(iterator(events), cursor=cursor,
                        retrieve_stored=retrieve, **options)
                else:
                    result = api.read_response_terminal(events, cursor=cursor, retrieve_stored=get, **options)
            except api.ResponseStreamProtocolError as error:
                assert error.response_id == item['id'], (name, str(error))
                results[name] = False
            else:
                assert result is item
                results[name] = True
            assert calls == ([] if events else [item['id']])
            if not current:
                continue
            assert results[name] == row['valid'], (name, results[name])
            assert cursor.sequence_number == (len(events) - (1 if row['valid'] else 2) if events else None)
            if asynchronous or name == 'filtered-prefix':
                continue
            try:
                result = api.read_response_resource(item, **options)
            except api.ResponseStreamProtocolError as error:
                assert not row['valid'] and error.response_id == item['id'], name
            else:
                assert row['valid'] and result is item, name
        return results

    first = asyncio.run(run(False))
    assert asyncio.run(run(True)) == first
    if current:
        # No content is allowed before a filtered terminal, even when the
        # prefix came from a different connection or a persisted cursor.
        for name in ('filtered-prefix', 'output_block'):
            row = rows[name]
            cursor = api.ResponseStreamCursor()
            try:
                api.read_response_terminal(row['events'][:-1], cursor=cursor, request=row['request'])
            except api.ResponseStreamProtocolError:
                pass
            else:
                raise AssertionError('No terminal in prefix')
            assert cursor.saw_output == (name == 'filtered-prefix')
            for lookup in (True, False):
                saved = api.ResponseStreamCursor(cursor.response_id, cursor.sequence_number,
                                                 saw_output=cursor.saw_output)
                try:
                    resource = api.read_response_terminal(
                        [] if lookup else row['events'][-1:], cursor=saved, request=row['request'],
                        retrieve_stored=(lambda _: row['resource']) if lookup else None)
                except api.ResponseStreamProtocolError:
                    assert cursor.saw_output and saved.sequence_number == cursor.sequence_number
                else:
                    assert not cursor.saw_output and resource is row['resource']
    node = json.loads(subprocess.check_output(['node', HERE / 'reader.mjs', directory,
        'current' if current else 'previous'], input=json.dumps(rows).encode(), timeout=20))
    assert node == first
    return first


def baseline():
    directory = Path('tools/serve_responses')
    verdicts = read(directory, False)
    packages = json.loads((HERE.parent / 'serve-observer-mov-release-20261213/registration/packages.json').read_bytes())
    from hashlib import sha256
    deployed = {}
    for role in ('primary', 'fallback'):
        receipt = packages[role]
        package = Path(receipt['package'])
        engine = package / 'engine'
        manifest = (engine / 'manifest.json').read_bytes()
        assert sha256((package / 'manifest.json').read_bytes()).hexdigest() == receipt['manifest_sha256']
        assert sha256(manifest).hexdigest() == receipt['engine_manifest_sha256']
        files = json.loads(manifest)['response_terminal_sdk_readers']
        for key, digest in files.items():
            assert receipt['client_files'][key] == digest == sha256((engine / 'clients' / key).read_bytes()).hexdigest()
        assert read(engine / 'clients' / directory, False) == verdicts
        deployed[role] = dict(manifest=receipt['manifest_sha256'], files=files)
    return dict(verdicts=verdicts, installed=deployed, readers=['sync', 'async', 'node'])


if __name__ == '__main__':
    if sys.argv[1:] == ['--baseline']:
        data = baseline()
    else:
        data = read(ROOT / 'tools/serve_responses', True)
    print(json.dumps(data, indent=2))

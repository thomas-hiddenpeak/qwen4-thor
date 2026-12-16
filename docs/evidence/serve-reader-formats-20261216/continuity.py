"""Offline check of task runtime identity, actual TLS captures and the SQLite source upgrade."""
from dataclasses import asdict
from hashlib import sha256
import gzip
import io
import json
from pathlib import Path
import sys
import tarfile
import tempfile
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(ROOT), str(HERE)]
from tools.project_tasks import engine, store, migration
from upgrade import check

CAPTURES = HERE.parent / 'serve-storage-task-continuity-20261216'


def read(path):
    return json.loads(path.read_bytes())


def replay():
    wire = json.loads(gzip.decompress((CAPTURES / 'wire.json.gz').read_bytes()))
    tasks = read(CAPTURES / 'tasks.json')
    assert len(wire) == 6 and wire.keys() == tasks.keys()
    results = {}
    for case, task in wire.items():
        first, second = task['exchanges']
        assert len((CAPTURES / (case + '-read.jsonl')).read_bytes().splitlines()) == 1
        record = read(CAPTURES / (case + '-read.jsonl'))
        responses = []
        for i, item in enumerate([first, second]):
            request = item['request']
            assert request['tool_choice'] == ('required', 'none')[i]
            response = engine.chat.read_sse(io.BytesIO(item['stream'].encode()))
            assert response.id == request['request_id'] and response.model == request['model']
            assert response.usage['prompt_tokens'] == json.loads(item['plan'])['prompt_tokens']
            responses.append(response)
        tool, answer = responses
        invocation, = engine.chat.prepare_tool_calls(tool, engine.VALIDATORS)
        assert asdict(invocation) == record['invocation']
        assert invocation.name == 'read_project_record'
        assert record['result']['source']['sha256'] == sha256((ROOT/'docs/MODEL.md').read_bytes()).hexdigest()
        # The task journal stores the exact serialized content after adding
        # the remaining budget. Verify the whole saved value before replay.
        content = second['request']['messages'][-1]['content']
        limits = dict(remaining_model_requests=1, remaining_tool_calls=0, final_response_required=True)
        assert json.loads(content) == dict(record['result'], application_budget=limits)
        sent = engine.chat.append_tool_results(first['request']['messages'], tool, {invocation.call_id: content})
        assert sent == second['request']['messages']
        assert task['final']['saved_tool_results'] == task['final']['tool_attempts'] == 1
        assert answer.finish_reason == 'stop' and answer.message['content'] == task['final']['answer']
        assert '[docs/MODEL.md:L1-L24]' in answer.message['content']
        results[case] = dict(reader=tasks[case]['reader_source'], messages=store.digest(sent),
                             call=store.digest(asdict(invocation)), answer=store.digest(answer.message))
    return results


def verify():
    index = read(ROOT / migration.REGISTRY)['releases']
    pin = index[-1]
    base = (HERE/'base.txt').read_text().strip()
    assert pin['source_commit'] == base and pin['release'] == 'pr708-main-' + base[:9]
    archive = HERE/'source-history.tar.gz'
    assert pin['evidence'] == archive.relative_to(ROOT).as_posix()
    assert pin['archive_sha256'] == sha256(archive.read_bytes()).hexdigest()
    with tarfile.open(archive) as source:
        assert len(source.getmembers()) == 18
        members = {m.name.removeprefix('pr708/source/'): sha256(source.extractfile(m).read()).hexdigest()
                   for m in source if m.isfile()}
        old = json.load(source.extractfile('pr708/source/' + migration.REGISTRY))
    assert members == pin['runtime_sources'] and old['releases'] == index[:-1]
    old_spec = dict(runtime_sources=members, budget_profile=engine.budget.PROFILE)
    current = engine.sources()
    # Only the packaged reader and reviewed source map changed. A previous
    # registry must refuse this transition.
    (ROOT/'build').mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT/'build') as parent, patch.object(
            migration, 'REGISTRY', str(Path(parent)/'compatibility.json')):
        Path(migration.REGISTRY).write_text(json.dumps(old))
        try:
            migration.supported(old_spec, current)
        except store.ContractError as error:
            assert error.code == 'runtime_unsupported'
        else:
            raise AssertionError('accepted unregistered runtime')
    assert migration.supported(old_spec, current) == pin['release']
    report = check()
    assert report == read(HERE/'upgrade.json')
    observed = report['checked']
    assert observed['verified_snapshot'] and observed['altered_source'] == 'runtime_unsupported'
    assert observed['repeated_tool_reads'] == 0 and observed['explicit_known_result_model_calls'] == 1
    assert {row['before'] for row in observed['tasks'].values()} == {
        'COMPLETED', 'TOOLS_PENDING', 'REQUEST_UNKNOWN', 'TOOL_UNKNOWN'}
    for name, task in observed['tasks'].items():
        assert task['before'] == task['after'] == report['states'][name]['state']
        assert not report['states'][name]['automatic_retry']
    results = replay()
    # The TLS captures predate the last reader upgrade. Pin both links.
    previous = read(HERE.parent/'serve-chat-argument-budgets-20261216/upgrade.json')
    assert previous['reader_digest'] == report['source_digest'] == store.digest(members)
    assert previous['source_digest'] == store.digest(index[-2]['runtime_sources'])
    assert all(row['reader'] == previous['source_digest'] for row in results.values())
    return results


if __name__ == '__main__':
    print(json.dumps(verify(),indent=2))

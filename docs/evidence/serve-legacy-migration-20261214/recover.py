"""Exercise persisted serial requests written by a prior project task runner."""
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
STATES = {'response':'RESPONSE_SAVED', 'plan':'TOOLS_PENDING', 'tool_started':'TOOL_UNKNOWN',
          'tool_returned':'TOOL_UNKNOWN', 'tool_result':'TOOLS_PENDING', 'complete':'COMPLETED'}


def previous():
    entries = json.loads((ROOT/'tools/project_tasks/compatible_runtimes.json').read_bytes())['releases']
    revision = json.loads((HERE/'upgrade.json').read_bytes())['commit']
    (index, release), = [(i, v) for i, v in enumerate(entries) if v.get('source_commit') == revision]
    return index, release['runtime_sources']


def write_previous(source):
    sys.path[:0] = [str(source), str(ROOT), str(ROOT/'tools/examples')]
    from tools.project_tasks import engine, store, test_tasks as t
    assert store.ROOT == source
    assert engine.sources() == previous()[1]
    root = source/'build/tasks'
    root.parent.mkdir(mode=0o700)
    store.init(root)
    for key, phase in STATES.items():
        project = source/'build'/key
        (project/'docs').mkdir(parents=True)
        shutil.copyfile(ROOT/'docs/MODEL.md', project/'docs/MODEL.md')
        task = store.task_name(t.BINDING['client_id'], key)
        store.create(root, task, engine.specification(t.BINDING, 'Read the opening lines', stream=False))
        client = t.FakeClient(batch=True, path='docs/MODEL.md')

        def checkpoint(kind, *_):
            if kind == key:
                raise InterruptedError(key)

        with store.open_task(root, task) as ledger:
            try:
                engine.run(ledger, t.BINDING, client, records=t.CountedRecords(project), checkpoint=checkpoint)
            except InterruptedError as exc:
                assert str(exc) == key and key != 'complete'
            assert engine.replay(ledger)['phase'] == phase
            assert client.calls[0]['parallel_tool_calls'] is False


def reads(path):
    record = path/'executions.jsonl'
    return record.read_bytes().splitlines() if record.exists() else []


def check(source):
    sys.path.insert(0, str(ROOT))
    from tools.project_tasks import migration, migration_fixtures, runner, store, test_tasks as t
    migration_fixtures.extract_runtime(previous()[0], source)
    subprocess.run([sys.executable, '-IB', __file__, '--write', source], check=True, timeout=30)
    root = source/'build/tasks'
    snapshots = {p: sha256(p.read_bytes()).hexdigest() for p in root.rglob('*.bin')}
    out = {}
    for key, phase in STATES.items():
        project = source/'build'/key
        before = reads(project)
        ticket = project/'migration.json'
        proposal = migration.prepare(root,t.BINDING,key,ticket,'Check the serial request limit')
        assert proposal['no_execution'] and json.loads(ticket.read_bytes())['state'] == phase
        migration.apply(root,t.BINDING,key,ticket,proposal['plan_sha256'])
        initial = runner.inspect(root,t.BINDING,key)
        assert initial['state'] == phase and reads(project) == before
        client = t.FakeClient(path='docs/MODEL.md')
        result = runner.resume(root,t.BINDING,key,client,records=t.CountedRecords(project))
        if phase == 'TOOL_UNKNOWN':
            assert result == initial and initial['allowed_actions'] == ['abandon']
            try:
                runner.resolve(root,t.BINDING,key,'repeat-read',initial['revision'],'Check blocked repeat')
            except store.ContractError as error:
                assert error.code == 'resolution_conflict'
            else:
                raise AssertionError('excess batch given another attempt')
            assert runner.inspect(root,t.BINDING,key) == initial
        elif phase == 'COMPLETED':
            assert result == initial
        else:
            assert result['state'] == 'FAILED' and result['outcome'] == 'response_or_business_contract'
        assert reads(project) == before and client.calls == [] and not client.preflight_calls
        out[key] = dict(before=phase,after=result['state'],prior_reads=len(before),
                        additional_reads=0,requests=0,actions=result['allowed_actions'])
    assert snapshots and all(sha256(p.read_bytes()).hexdigest() == v for p,v in snapshots.items())
    print(json.dumps(dict(tasks=out,unchanged_wires=len(snapshots)),indent=2))


if __name__ == '__main__':
    os.umask(0o077)
    if len(sys.argv) == 3 and sys.argv[1] == '--write':
        write_previous(Path(sys.argv[2]))
    else:
        with tempfile.TemporaryDirectory(dir=ROOT/'build') as tmp:
            check(Path(tmp)/'prior')

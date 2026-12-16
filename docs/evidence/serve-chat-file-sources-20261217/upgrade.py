"""Check an explicit upgrade in an isolated copy of the pre-change runtime."""
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.project_tasks import engine, migration, migration_fixtures, store


def review():
    helper=HERE.parent/'serve-task-source-upgrade-20261214/verify.py'
    spec=importlib.util.spec_from_file_location('history',helper)
    history=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(history)
    data=json.loads((ROOT/migration.REGISTRY).read_bytes())['releases']
    current=engine.sources()
    old=data[-1]
    base=(HERE/'base.txt').read_text().strip()
    assert json.loads((HERE/'sources.json').read_bytes())=={'769':base}
    assert old['source_commit']==base and old['release']=='pr769-main-'+base[:9]
    assert ROOT/old['evidence']==HERE/'pr769-source.tar.gz'
    previous=old['runtime_sources']
    assert len(current)==18 and current.keys()==previous.keys()
    assert {k for k in current if current[k]!=previous[k]}=={migration.REGISTRY,'tools/examples/chat_client.py'}
    prior=json.loads((HERE.parent/'serve-stored-audio-headers-20261217/thor.json').read_bytes())
    assert store.digest(previous)==prior['reader_digest']
    (ROOT/'build').mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT/'build') as folder:
        path=Path(folder)/'old'
        migration_fixtures.extract_runtime(len(data)-1,path)
        assert all(sha256((path/k).read_bytes()).hexdigest()==v for k,v in previous.items())
        registry=path/migration.REGISTRY
        assert json.loads(registry.read_bytes())['releases']==data[:-1]
        contract=dict(runtime_sources=previous,budget_profile=engine.budget.PROFILE)
        with patch.object(migration,'REGISTRY',str(registry)):
            try:
                migration.supported(contract,current)
            except store.ContractError as error:
                assert error.code=='runtime_unsupported'
            else:
                raise AssertionError('unreviewed runtime accepted')
        assert migration.supported(contract,current)==old['release']
        writer=json.loads(subprocess.check_output([sys.executable,'-IB',helper,'--old-writer',path]))
        assert writer['runtime']==previous
        checked=history.verify_anchor(path,writer)
        assert checked['verified_snapshot'] and checked['repeated_tool_reads']==0
        assert checked['altered_source']=='runtime_unsupported'
    return dict(writer=store.digest(previous),reader_digest=store.digest(current),checked=checked)


if __name__=='__main__':
    print(json.dumps(review(),indent=2))

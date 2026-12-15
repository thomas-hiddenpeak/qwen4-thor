"""Reopen the preceding task writer. Never run a live model or dispatch a real tool."""
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.project_tasks import engine, migration, migration_fixtures, store


def check():
    (ROOT / 'build').mkdir(exist_ok=True)
    base = (HERE / 'base.txt').read_text().strip()
    helper = HERE.parent / 'serve-task-source-upgrade-20261214/verify.py'
    spec = importlib.util.spec_from_file_location('history', helper)
    history = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(history)
    versions = json.loads((ROOT / migration.REGISTRY).read_bytes())['releases']
    index, = [i for i, v in enumerate(versions) if v.get('source_commit') == base]
    current = engine.sources()
    with tempfile.TemporaryDirectory(dir=ROOT / 'build') as temp:
        old = Path(temp) / 'old'
        migration_fixtures.extract_runtime(index, old)
        prior = json.loads(subprocess.check_output([sys.executable, '-IB', helper, '--old-writer', old]))
        sources = prior['runtime']
        assert sources == versions[index]['runtime_sources'] and len(sources) == 18
        changed = sorted(k for k in current if current[k] != sources[k])
        assert changed == ['tools/examples/chat_client.py', 'tools/examples/tool_recovery.py',
                           migration.REGISTRY, 'tools/project_tasks/engine.py']
        assert json.loads((old / migration.REGISTRY).read_bytes())['releases'] == versions[:index]
        result = history.verify_anchor(old, prior)
        return dict(commit=base, affected=changed, source_digest=store.digest(sources),
                    reader_digest=store.digest(current), states=prior['states'], checked=result)


if __name__ == '__main__':
    print(json.dumps(check(), indent=2))

"""Freeze the reader used by the task transition checks before changing the client."""
from pathlib import Path
import hashlib, io, json, subprocess, sys, tarfile, gzip, tempfile, importlib.util
w=Path(__file__).resolve().parent
repo=w.parents[1]
staged=repo; work=staged/'docs/evidence'/w.name
sys.path[:0]=[str(staged),str(repo)]
from tools.project_tasks import engine,migration,store,migration_fixtures
assert store.ROOT==staged and Path(engine.chat.__file__)==staged/'tools/examples/chat_client.py'
def read(p):return json.loads(p.read_bytes())
def sha(b):return hashlib.sha256(b).hexdigest()
def save(path,data):
    path.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')
old='f1b2f6d224266b4ffe70c28c4fd2d7249cf5e391'
archive=work/'source-history.tar.gz'
tasks=repo/'docs/evidence/serve-chat-logprobs-binding-20261215/upgrade.json'
data={p:subprocess.check_output(['git','show',old+':'+p],cwd=repo) for p in engine.RUNTIME_FILES}
sources={p:sha(b) for p,b in sorted(data.items())}
assert len(sources)==18
assert read(tasks)['reader_digest']==store.digest(sources)
buf=io.BytesIO()
with tarfile.open(fileobj=buf,mode='w') as tar:
    for p,v in sorted(data.items()):
        member=tarfile.TarInfo('pr611/source/'+p)
        member.size=len(v);tar.addfile(member,io.BytesIO(v))
archive.write_bytes(gzip.compress(buf.getvalue(),mtime=0))
registry=json.loads(data[migration.REGISTRY])
index=len(registry['releases'])
assert read(staged/migration.REGISTRY)==registry
assert all(r['runtime_sources']!=sources for r in registry['releases'])
registry['releases'].append(dict(archive_sha256=sha(archive.read_bytes()),budget_profile=engine.budget.PROFILE,
    evidence=archive.relative_to(staged).as_posix(),release='pr611-main-'+old[:9],runtime_sources=sources,source_commit=old))
save(staged/migration.REGISTRY,registry)
changed=sorted(k for k,v in engine.sources().items() if v!=sources[k])
assert changed==['tools/examples/chat_client.py','tools/examples/tool_recovery.py','tools/project_tasks/compatible_runtimes.json','tools/project_tasks/engine.py']
helper=repo/'docs/evidence/serve-task-source-upgrade-20261214/verify.py'
spec=importlib.util.spec_from_file_location('anchor',helper)
checks=importlib.util.module_from_spec(spec);spec.loader.exec_module(checks)
with tempfile.TemporaryDirectory(dir=staged/'build') as temp:
    hist=Path(temp)/'prior'
    migration_fixtures.extract_runtime(index,hist)
    written=json.loads(subprocess.check_output([sys.executable,'-IB',helper,'--old-writer',hist]))
    assert written['runtime']==sources
    result=checks.verify_anchor(hist,written)
    save(work/'upgrade.json',dict(commit=old,source_digest=store.digest(sources),reader_digest=store.digest(engine.sources()),
        archive_sha256=sha(archive.read_bytes()),affected=changed,states=written['states'],checked=result))
    print(index+1,changed,str(result)[-230:])

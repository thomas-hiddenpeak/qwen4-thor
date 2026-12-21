"""Restore public release lookups in isolated directories, without any HTTP."""
from copy import deepcopy
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import tempfile

ROOT = Path.cwd()
sys.path.insert(0, str(ROOT))
from tools.examples.test_response_project_receipt import RecordedResponses, lookup, store

DRIVER = ROOT/'docs/evidence/serve-project-terminal-loss-20261221/matrix.py'
spec = importlib.util.spec_from_file_location('capture',DRIVER)
capture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(capture)
SOURCES = {792:'serve-storage-guard-release-20261216',794:'serve-combined-delivery-20261217'}


def edit(path, value):
    def change(row):
        for field in path[:-1]:
            row = row[field]
        row[path[-1]] = value
    return change


INTENT = {
    'bool-version':edit(['version'],True),
    'changed-answer-key':edit(['answer_key'],'unrelated-answer'),
    'different-job':edit(['call','key'],'unrelated-call'),
    'typed-temperature':edit(['call','body','temperature'],False),
}
RESULT = {
    'answer-key':edit(['answer','key'],'unrelated-answer'),
    'parent':edit(['answer','body','previous_response_id'],'resp_other'),
    'call-id':edit(['answer','body','input',0,'call_id'],'call_other'),
    'output':edit(['answer','body','input',0,'output'],'{"publication_revision": 4}'),
    'numeric-store':edit(['answer','body','store'],1),
    'nested-strict':edit(['answer','body','tools',0,'strict'],1),
    'operation':edit(['answer','body','metadata','turn'],'call'),
    'hash':edit(['source','sha256'],'1'*64),
    'citation':edit(['source','citation'],'[other:L4-L6]'),
    'revision':edit(['source','publication_revision'],99),
    'claim':edit(['binding','call_id'],'call_other'),
}


def exercise(revision, name):
    record = 'docs/evidence/'+name+'/issued.json'
    digest = hashlib.sha256(Path(record).read_bytes()).hexdigest()
    rec = RecordedResponses()
    result = {}
    with tempfile.TemporaryDirectory(dir=ROOT/'.q4t-work') as tmp, capture.watch(record) as poll:
        root = Path(tmp)/'query'
        first = lookup.prepare(root,scope='thor',model=rec.call['model'],record=record,sha256=digest)
        rec.call['metadata'] = first['body']['metadata']
        def original():
            return lookup.original(root,scope='thor')
        def reuse():
            return lookup.answer_request(root,scope='thor',resource=rec.call)
        def inject(target, variations, methods):
            path = root/target
            row = lookup._load(path)
            backup = Path(tmp)/target
            path.rename(backup)
            for case, change in variations.items():
                item = deepcopy(row)
                change(item)
                lookup._save(path,item)
                snapshot = {p:p.read_bytes() for p in root.iterdir()}
                outcomes = []
                for method in methods:
                    try:
                        method()
                    except lookup.ReleaseLookupError as error:
                        outcomes.append(error.code)
                    else:
                        outcomes.append('returned')
                    assert {p:p.read_bytes() for p in root.iterdir()} == snapshot
                result[case] = outcomes
                path.unlink()
            backup.rename(path)
            assert not poll()
        inject('intent',INTENT,[original])
        assert original() == first
        answer, proof, did_read = reuse()
        assert did_read is True and proof == dict(publication_revision=revision,sha256=digest,
                                                  citation='['+record+':L4-L6]')
        assert answer['key'] == first['key'][:-5]+'-answer'
        assert answer['body']['previous_response_id']==rec.call['id']
        assert answer['body']['input']==[dict(type='function_call_output',call_id=rec.call['output'][0]['call_id'],
                                             output=json.dumps(dict(publication_revision=revision)))]
        assert poll() == [32,16]
        inject('result',RESULT,[original,reuse])
        assert original()==first and reuse()==(answer,proof,False)
        assert not poll()
    return dict(cases=result,reads=[32,16],sha256=digest,stable=True)


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Enable assertions')
    print(json.dumps({k:exercise(k,v) for k,v in SOURCES.items()},indent=2))

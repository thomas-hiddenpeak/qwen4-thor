"""Check intact manual directories both ways using the original source."""
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import tempfile

sys.path.insert(0,str(Path.cwd()))
from tools.examples.test_response_project_receipt import RecordedResponses, lookup

OLD = '5a8410204b23dbec210aab9b59ffaaf799b5a75d8ee5b442c4fa417ab474e65a'


def paired_changes(writer):
    # Change two correlated values, but only in a single well-formed file.
    api = RecordedResponses()
    with tempfile.TemporaryDirectory(dir='.q4t-work') as tmp:
        path = Path(tmp).resolve()/'operation'
        opts = dict(api.options)
        opts.pop('tenant')
        first = writer.prepare(path,scope='thor',**opts)
        api.call['metadata'] = first['body']['metadata']
        request = dict(scope='thor',resource=api.call)
        answer, proof, executed = writer.answer_request(path,**request)
        assert executed and proof['publication_revision']==792
        current = path/'result'
        saved = lookup._load(current)
        current.rename(path/'original')
        saved['source']['publication_revision'] = 100
        saved['answer']['body']['input'][0]['output'] = json.dumps(dict(publication_revision=100))
        lookup._save(current,saved)
        before = {p:p.read_bytes() for p in path.iterdir()}
        try:
            _, changed, again = lookup.answer_request(path,**request)
            assert not again and changed['publication_revision']==100
            outcome = 'undetected_legacy_conflict'
        except lookup.ReleaseLookupError as error:
            outcome = error.code
        assert {p:p.read_bytes() for p in path.iterdir()} == before
        (path/'original').replace(current)
        assert lookup.answer_request(path,**request)==(answer,proof,False)
        return outcome


def exercise(writer, reader, finish):
    api = RecordedResponses()
    with tempfile.TemporaryDirectory(dir='.q4t-work') as tmp:
        path = Path(tmp).resolve()/'operation'
        opts = dict(api.options)
        opts.pop('tenant')
        original = writer.prepare(path,scope='thor',**opts)
        api.call['metadata'] = original['body']['metadata']
        def get(module):
            return module.answer_request(path,scope='thor',resource=api.call)
        if finish:
            answer, proof, executed = get(writer)
            assert executed
        raw = {p:p.read_bytes() for p in path.iterdir()}
        assert reader.original(path,scope='thor') == original
        item, source, fresh = get(reader)
        assert fresh is not finish
        if finish:
            assert (answer,proof) == (item,source)
            assert {p:p.read_bytes() for p in path.iterdir()} == raw
        assert source['publication_revision']==792
        assert writer.original(path,scope='thor') == original
        assert get(writer) == (item,source,False)
        assert {p:p.read_bytes() for p in raw} == raw
        return dict(executed_on_handoff=fresh,unchanged=True,revision=source['publication_revision'])


if __name__ == '__main__':
    old = Path(sys.argv[1])
    if not __debug__ or hashlib.sha256(old.read_bytes()).hexdigest()!=OLD:
        raise SystemExit('Check baseline and Python assertions')
    spec = importlib.util.spec_from_file_location('previous',old)
    previous = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(previous)
    cases = {direction+'/'+label:exercise(writer,reader,finished)
             for direction,writer,reader in [('upgrade',previous,lookup),('rollback',lookup,previous)]
             for label,finished in [('prepared',False),('answered',True)]}
    print(json.dumps(dict(previous_sha256=OLD,cases=cases,
                          same_file=dict(legacy=paired_changes(previous),current=paired_changes(lookup))),indent=2))

"""Check interruption, completed proofs and both directions of source rollback."""
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import tempfile

sys.path.insert(0,str(Path.cwd()))
from tools.examples.test_response_project_receipt import RecordedChat, lookup

OLD = '8974937d121455baaec477f1974f460326eb2b9b361cb5efe1754dd42b976859'


def exercise(writer, reader, structured, finished):
    rec = RecordedChat()
    if structured:
        rec.structured()
    rec.options['structured'] = structured
    if not finished:
        rec.interrupt = 'answer-first'
    with tempfile.TemporaryDirectory(dir='.q4t-work') as tmp:
        op = Path(tmp).resolve()/'task'
        def job(module):
            return module.ChatReleaseLookup(op,rec.api,**rec.options)
        try:
            proof = job(writer).start(capabilities=rec.caps)
        except ConnectionResetError:
            assert not finished
            proof = None
        assert bool(proof)==finished
        assert [name for name,key in rec.calls]==['tool-first','answer-first']
        rec.interrupt = None
        claim = lookup._load(op/'claim')
        assert ('fields' in claim)==(writer is lookup)
        if reader is lookup:
            # The old writer did not bind optional accounting. Its immutable
            # message and call ID still suffice to reject a different call.
            original = (op/'received').rename(op.parent/'original')
            capture = lookup._ChatEvents(op,lookup._load(op/'intent'))
            capture.create()
            for line in rec.wire['tool-lookup'].replace(claim['call_id'],'call_other').encode().splitlines(keepends=True):
                capture(line)
            try:
                job(reader).resume(capabilities=rec.caps)
            except Exception as error:
                assert lookup.release_lookup_error_code(error)=='lookup_invalid'
            else:
                raise AssertionError('accepted a different call')
            assert len(rec.calls)==2
            original.replace(op/'received')
        before = {p:p.read_bytes() for p in op.iterdir()}
        recovered = job(reader).resume(capabilities=rec.caps)
        assert recovered['publication_revision']==792 and recovered['call_id']==claim['call_id']
        if finished:
            assert proof==recovered and before=={p:p.read_bytes() for p in op.iterdir()}
        else:
            assert rec.calls[-1]==('answer-lookup',rec.calls[1][1])
        snapshot = {p:p.read_bytes() for p in op.iterdir()}
        assert job(writer).resume(capabilities=rec.caps)==recovered
        assert snapshot=={p:p.read_bytes() for p in op.iterdir()}
        return dict(revision=recovered['publication_revision'],calls=[name for name,key in rec.calls],
                    rejected_swapped_call=reader is lookup)


if __name__ == '__main__':
    old = Path(sys.argv[1])
    if not __debug__ or hashlib.sha256(old.read_bytes()).hexdigest()!=OLD:
        raise SystemExit('Expected unchanged baseline and Python assertions')
    spec = importlib.util.spec_from_file_location('previous',old)
    previous = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(previous)
    print(json.dumps(dict(previous_sha256=OLD,cases={
        '/'.join((direction,fmt,stage)):exercise(writer,reader,fmt=='json',stage=='offline')
        for direction,writer,reader in [('upgrade',previous,lookup),('rollback',lookup,previous)]
        for fmt in ('text','json') for stage in ('interrupted','offline')}),indent=2))

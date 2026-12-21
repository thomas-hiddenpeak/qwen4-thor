"""Exercise both directions of source rollback on isolated Chat directories."""
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import tempfile

sys.path.insert(0,str(Path.cwd()))
from tools.examples.test_response_project_receipt import RecordedChat, chat_tool_terminal, lookup

OLD = '82553d88bcdf0cd35030302d9fbbc54324b65935e6c8fd0accaa647e9e5771e4'


def observe(reader, directory, rec, start):
    job = reader.ChatReleaseLookup(directory,rec.api,**rec.options)
    before = len(rec.calls)
    try:
        (job.start if start else job.resume)(capabilities=rec.caps)
    except Exception as error:
        code = reader.release_lookup_error_code(error)
        if not code:
            raise
    else:
        raise AssertionError('unexpected answer')
    return [code,[k for k,_ in rec.calls[before:]]]


def exercise(previous, structured, finish):
    rec = RecordedChat()
    if structured:
        rec.structured()
    rec.options['structured'] = structured
    wire = chat_tool_terminal(rec, finish=finish, refusal='private note' if finish=='stop' else None)
    rec.wire['tool-first'] = rec.wire['tool-lookup'] = wire
    with tempfile.TemporaryDirectory(dir='.q4t-work') as tmp:
        op = Path(tmp).resolve()/'task'
        # The old reader recorded only the stream. Verify the key once before
        # persisting any decision. Then the old reader must stay offline.
        before = observe(previous,op,rec,True)
        upgrade = observe(lookup,op,rec,False)
        assert rec.calls[0][1] == rec.calls[1][1]
        snapshot = {k:k.read_bytes() for k in op.iterdir()}
        rollback = observe(previous,op,rec,False)
        assert snapshot == {k:k.read_bytes() for k in op.iterdir()}
        restored = observe(lookup,op,rec,False)
        assert snapshot == {k:k.read_bytes() for k in op.iterdir()}
        assert not (op/'claim').exists() and not (op/'final').exists()
        return [before,upgrade,rollback,restored]


if __name__ == '__main__':
    old = Path(sys.argv[1])
    if not __debug__ or hashlib.sha256(old.read_bytes()).hexdigest()!=OLD:
        raise SystemExit('Expected the unchanged baseline and Python assertions')
    spec = importlib.util.spec_from_file_location('previous',old)
    previous = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(previous)
    print(json.dumps(dict(previous_sha256=OLD,cases={
        fmt+'/'+finish:exercise(previous,fmt=='json',finish)
        for fmt in ('text','json') for finish in ('stop','length','content_filter')}),indent=2))

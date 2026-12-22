"""Check both directions across Chat v4/v5 on throwaway operation directories."""
from hashlib import sha256
import json
from pathlib import Path
import runpy
import sys
from tempfile import TemporaryDirectory

driver = runpy.run_path(str(Path(__file__).with_name('matrix.py')))
current = driver['current']


def snapshot(op):
    return {p.name:p.read_bytes() for p in op.iterdir()}


def pair(writer,reader,kind,typed):
    rec = driver['sample'](typed,'same')
    revision = 794 if typed else 792
    if kind=='pending':
        rec.interrupt = 'answer-first'
    with TemporaryDirectory(dir=Path.cwd()/'.q4t-work') as tmp, driver['fixture']['watch'](rec.options['record']) as poll:
        op = Path(tmp)/'operation'

        def job(ver):
            return ver.ChatReleaseLookup(op,rec.api,**rec.options)

        try:
            proof = job(writer).start(capabilities=rec.caps)
            assert kind!='pending' and proof['publication_revision']==revision
        except ConnectionResetError:
            assert kind=='pending'
        assert poll()==[32,16] and [k for k,_ in rec.calls]==['tool-first','answer-first']
        if kind=='lost-proof':
            (op/'final').unlink()
        before = snapshot(op)
        answer_key = rec.calls[-1][1]
        rec.calls.clear()
        try:
            actual = job(reader).resume(capabilities=None if kind=='complete' else rec.caps)
        except ValueError as exc:
            assert writer is current and 'unrelated Chat operation' in str(exc)
            assert not rec.calls and before==snapshot(op)
            result = 'version-rejected'
        else:
            assert reader is current and actual['publication_revision']==revision
            after = snapshot(op)
            assert rec.calls==([] if kind=='complete' else [('answer-lookup',answer_key)])
            if kind=='complete':
                assert before==after
            elif kind=='lost-proof':
                assert after.pop('final') and before==after
            else:
                assert after.pop('final') and after.pop('answer-tip')
                assert after.pop('answer-history').startswith(before.pop('answer-history')) and before==after
            result = 'resumed'
        sends = len(rec.calls)
        recovered = job(writer).resume(capabilities=rec.caps)
        assert recovered['publication_revision']==revision
        assert job(writer).resume(capabilities=None)==recovered
        assert rec.calls==([] if kind=='complete' else [('answer-lookup',answer_key)])
        assert not poll()
        return dict(writer=writer._CHAT_FORMAT,reader=reader._CHAT_FORMAT,case=kind,typed=typed,
                    result=result,reader_requests=sends,reads=1,final=recovered['publication_revision'])


if __name__=='__main__':
    if not __debug__:
        raise SystemExit('Enable Python assertions')
    previous,out = map(Path,sys.argv[1:])
    old = driver['module'](previous)
    rows = [pair(a,b,kind,typed) for a,b in ((old,current),(current,old))
            for kind in ('pending','lost-proof','complete') for typed in (False,True)]
    out.write_text(json.dumps(dict(previous_sha256=sha256(previous.read_bytes()).hexdigest(),
                                   rows=rows),indent=2)+'\n')

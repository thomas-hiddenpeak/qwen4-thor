"""Test interruption followed by an internally consistent but different GET."""
from pathlib import Path
import sys,tempfile,json
from unittest.mock import patch
w=Path(__file__).resolve().parent
root=w.parents[1]
sys.path.insert(0,str(root))
from tools.examples import response_project_receipt as app
from tools.examples.test_response_project_receipt import RecordedResponses

def check(kind):
    with tempfile.TemporaryDirectory(dir=w) as d,patch.object(app,'_read_revision', wraps=app._read_revision) as read:
        path=Path(d)/'job'
        api=RecordedResponses()
        job=lambda:app.ResponsesReleaseLookup(path,api,**api.options)
        events=api.events
        def cut():
            rows=events()
            if kind=='changed-item':
                rows[2]['item']['id']='msg_replaced'
                return rows[:3]
            rows[4]['delta']='7' if kind=='extends' else '9'
            return rows[:5]
        with patch.object(api,'events',cut):
            try:job().start(capabilities=api.caps)
            except app.responses.ResponseStreamProtocolError:pass
            else:raise AssertionError('transport must have been interrupted')
        assert (path/'answer-id').is_file() and not (path/'final').exists()
        try:
            value=job().resume(capabilities=api.caps)
            outcome=value['publication_revision']
        except Exception as exc:
            outcome=type(exc).__name__
        return dict(outcome=outcome,final=(path/'final').is_file(),reads=read.call_count,
                    requests=[r[0] for r in api.requests])

if __name__=='__main__':
    print(json.dumps({name:check(name) for name in ('changed-text','changed-item','extends')}))

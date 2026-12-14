"""Exercise real, saved sampling replies with private synthetic journal metadata."""
from dataclasses import asdict
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT/'docs/evidence/serve-sampling-20261108/business-01'
sys.path[:0] = [str(ROOT/'tools/examples')]
import chat_client as c
import tool_recovery as r


def digest(data):
    return sha256(data).hexdigest()


def replay(label, temp):
    req = json.loads((DATA/(label+'.request.json')).read_bytes())
    wire = (DATA/(label+'.wire')).read_bytes()
    reply = (c.read_sse if req['stream'] else c.read_json)(BytesIO(wire))
    assert req['n'] == 2 and isinstance(reply, c.MultiCompletion)
    assert [v['finish_reason'] for v in reply.choices] == ['stop', 'stop']
    # The original SDK did not submit journal credentials. They are local only.
    body = dict(req, parse_response=True, request_id=reply.id,
                cancel_token=digest(('fixture-' + label).encode()))
    info = dict(wire_sha256=digest(wire), candidates=[])
    for index in range(2):
        run = temp/(label+'-'+str(index))
        run.mkdir(mode=0o700)
        def save(name, data):
            r.save_receipt(run/name, data)
        def inspect():
            before = {f.name: digest(f.read_bytes()) for f in run.iterdir()}
            result = r.inspect_recovery(run)
            assert {f.name: digest(f.read_bytes()) for f in run.iterdir()} == before
            assert not result['automatic_retry'] and not result['pending_tool_calls']
            assert result['attempted_tool_calls'] == 0 and result['requests'] == 1
            return result
        with r.journal_lock(run, create=True):
            save('run-started.json', dict(journal_version=c.COMPLETION_RECEIPT_VERSION,
                 initial_messages=req['messages'], model=req['model'], max_requests=2, max_tool_calls=1))
            save('capabilities.json', json.loads((DATA/'capabilities.json').read_bytes()))
            save('round-00-request.json', body)
            save('round-00-submitted.json', dict(request_id=body['request_id']))
            (run/'round-00-wire.bin').write_bytes(wire)
            save('round-00-response.json', asdict(reply))
        assert inspect()['state'] == 'CHOICE_REQUIRED'
        save('round-00-choice.json', r.choice_receipt(reply, wire, index))
        selected = inspect()
        assert selected['state'] == 'FINAL_RESPONSE_SAVED'
        history = c.append_final(req['messages'], reply.select(index))
        assert selected['messages'] == history
        save('round-00-history.json', history)
        save('completed.json', dict(messages=history, requests=1, tool_calls=0))
        done = inspect()
        assert done['state'] == 'COMPLETED' and done['messages'] == history
        info['candidates'].append(dict(index=index, history_sha256=digest(c.dump_json(history).encode())))
    return info


def run():
    (ROOT/'build').mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT/'build') as tmp, \
            patch('socket.socket.connect', side_effect=AssertionError('network forbidden')):
        return {k:replay(k, Path(tmp)) for k in ('sampled-json', 'sampled-sse', 'strict')}


if __name__ == '__main__':
    print(json.dumps(run(), indent=2))

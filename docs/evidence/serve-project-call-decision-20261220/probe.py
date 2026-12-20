"""Replay a terminal, then substitute a call for the same stored response."""
from copy import deepcopy
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path.cwd()))
from tools.examples.test_response_project_receipt import ResponsesRecoveryTests, lookup


def deny(call, kind):
    if kind == 'refusal':
        call['output'] = [dict(type='message', id='msg_declined', role='assistant', status='completed',
                               content=[dict(type='refusal', refusal='private reason')])]
        return
    call.update(status=kind, completed_at=None, output=[])
    if kind == 'incomplete':
        call['incomplete_details'] = dict(reason='max_output_tokens')
    if kind == 'failed':
        call['error'] = dict(code='server_error', message='private reason')


def run(entry, kind):
    case = ResponsesRecoveryTests()
    case.setUp()
    try:
        api = case.api
        original = deepcopy(api.call)
        if entry == 'manual':
            data = lookup.prepare(case.root, scope='local',
                                  **{k: v for k, v in api.options.items() if k != 'tenant'})
            api.call['metadata'] = data['body']['metadata']
        if entry in ('poll', 'lookup'):
            if entry == 'poll':
                api.pending = 'queued'
                expected = lookup.responses.ResponsePending
            else:
                api.interrupt = 'call-create'
                expected = ConnectionResetError
            with case.assertRaises(expected):
                case.job().start(capabilities=case.caps)
            api.interrupt = api.pending = None
        deny(api.call, kind)
        outcomes = []
        for first in (True, False):
            if not first:
                api.call = dict(original, metadata=api.call['metadata'])
            try:
                if entry == 'manual':
                    lookup.answer_request(case.root, scope='local', resource=api.call)
                elif first and entry == 'create':
                    case.job().start(capabilities=case.caps)
                else:
                    case.resume()
                outcomes.append('tool dispatched')
            except (ValueError, lookup.UnresolvedRead) as exc:
                outcomes.append(lookup.release_lookup_error_code(exc))
        files = sorted(p.name for p in case.root.iterdir())
        assert all(b'private reason' not in p.read_bytes() for p in case.root.iterdir())
        return dict(entry=entry, terminal=kind, outcomes=outcomes, reads=case.read.call_count,
                    requests=[r[0] for r in api.requests], files=files)
    finally:
        case.doCleanups()


if __name__ == '__main__':
    print(json.dumps([run(entry, status) for entry in ('create', 'lookup', 'poll', 'manual')
                      for status in ('refusal', 'cancelled', 'incomplete', 'failed')]))

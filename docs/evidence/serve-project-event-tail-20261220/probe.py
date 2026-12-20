"""Replay the conflicting replies with a whole or a shortened event file."""
import json
from pathlib import Path
import sys
from unittest.mock import patch

sys.path.insert(0, str(Path.cwd()))
sys.path.insert(0, str(Path(__file__).parent))
from tools.examples import test_response_project_receipt as fixtures
from reopen import reader


def run(chat, cut):
    app = fixtures.lookup
    case = (fixtures.ChatReleaseTests if chat else fixtures.ResponsesRecoveryTests)()
    case.setUp()
    try:
        if chat:
            ident = case.cut_before_arguments_finish()
            case.client.wire['tool-lookup'] = case.client.wire['tool-lookup'].replace(ident, 'new_call')
            expected = case.client.requests['answer-first']
            expected['body'] = expected['body'].replace(ident, 'new_call')
            target = case.root/'received'
        else:
            make = case.api.events

            def events():
                values = make()
                values[4]['delta'] = '9'
                return values[:5]

            with patch.object(case.api, 'events', events), case.assertRaises(app.responses.ResponseStreamProtocolError):
                case.job().start(capabilities=case.caps)
            target = case.root/'answer-events'
        data = target.read_bytes()
        if cut:
            first = 32 + 36 + int.from_bytes(data[32:36], 'big')
            assert 32 < first < len(data)
            target.write_bytes(data[:first])
        try:
            result = case.job().resume(capabilities=case.caps)
            outcome = 'ok ' + str(result['publication_revision'])
        except (ValueError, app.UnresolvedRead, app.chat_client.ProtocolError,
                app.responses.ResponseStreamProtocolError) as exc:
            outcome = type(exc).__name__
        return dict(transport='chat' if chat else 'responses', cut=cut,
                    frames_size=[len(data), first if cut else len(data)],
                    outcome=outcome, reads=case.read.call_count, final=(case.root/'final').exists(),
                    calls=[k[0] for k in (case.client.calls if chat else case.api.requests)])
    finally:
        case.doCleanups()


if __name__ == '__main__':
    app = reader(sys.argv[1]) if len(sys.argv) == 2 else fixtures.lookup
    with patch.object(fixtures, 'lookup', app):
        print(json.dumps([run(chat, cut) for chat in (True, False) for cut in (False, True)], indent=2))

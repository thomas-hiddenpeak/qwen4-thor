import unittest
from types import SimpleNamespace

from .stream_client import (ResponseStreamError, ResponseStreamProtocolError,
                            read_response_terminal, read_response_terminal_async)


class ResponseTerminalTests(unittest.IsolatedAsyncioTestCase):
    def test_all_final_resources_preserve_identity_and_output(self):
        for status in ('completed', 'failed', 'incomplete'):
            with self.subTest(status=status):
                response = SimpleNamespace(id='resp_1', status=status, output=[{'arguments': '{'}])
                event = SimpleNamespace(type='response.' + status, response=response)
                self.assertIs(read_response_terminal([event], response_id='resp_1'), response)

    def test_error_keeps_details_after_an_observed_resource(self):
        events = [{'type': 'response.created', 'response': {'id': 'resp_1'}},
                  {'type': 'error', 'code': 'object_commit_unknown', 'param': None,
                   'message': 'Retrieve resp_1 before retrying', 'sequence_number': 16}]
        with self.assertRaises(ResponseStreamError) as raised:
            read_response_terminal(events)
        error = raised.exception
        self.assertIs(error.event, events[-1])
        self.assertEqual((error.code, error.param, error.response_id, error.sequence_number, str(error)),
                         ('object_commit_unknown', None, 'resp_1', 16, events[-1]['message']))
        final = {'type': 'response.completed', 'response': {'id': 'resp_1', 'status': 'completed'}}
        with self.assertRaises(ResponseStreamError) as late:
            read_response_terminal([final, events[-1]])
        self.assertIs(late.exception.event, events[-1])

    def test_truncated_replays_id_changes_and_contradictory_terminals(self):
        resource = {'id': 'resp_1', 'status': 'completed'}
        final = {'type': 'response.completed', 'response': resource}
        for events in ([], [{'type': 'response.output_text.delta', 'delta': 'x'}],
                       [final, final], [final, {'type': 'response.in_progress'}],
                       [{'type': 'response.incomplete', 'response': resource}],
                       [{'type': 'response.completed', 'response': {'id': 'resp_2'}}],
                       [{'type': 'response.completed'}]):
            with self.subTest(events=events), self.assertRaises(ResponseStreamProtocolError) as raised:
                read_response_terminal(events, response_id='resp_1')
            self.assertEqual(raised.exception.response_id, 'resp_1')

    async def test_async_preserves_iterator_errors_including_after_terminal(self):
        failure = OSError('connection lost')
        resource = {'id': 'resp_1', 'status': 'failed', 'error': {'code': 'server_error'}}

        async def events(fail):
            yield {'type': 'response.failed', 'response': resource}
            if fail:
                raise failure

        self.assertIs(await read_response_terminal_async(events(False)), resource)
        with self.assertRaises(OSError) as raised:
            await read_response_terminal_async(events(True))
        self.assertIs(raised.exception, failure)

"""Verify automatic and client-tool steering successors using official SDK events."""
import hashlib
import json
from pathlib import Path
import re
import ssl
import sys

import openai

from websocket_business_sdk import CREATE, TOOL, as_json, save


def receive(connection, journal, lane):
    event = as_json(connection.recv())
    journal.append(event)
    assert event.get('stream_id') == lane, (lane, event)
    return event


def start(connection, journal, lane, body, steer):
    connection.response.create(**CREATE, stream_id=lane, **body)
    created = receive(connection, journal, lane)
    assert created['type'] == 'response.created', created
    parent = created['response']['id']
    connection.response.steer(previous_response_id=parent, input=steer)
    return parent


def control(event, kind, parent, steer_id):
    assert event['type'] == kind and event['steer']['previous_response_id'] == parent, event
    assert event['steer']['id'] == steer_id


def run(connection, journal, config, *, with_tool):
    lane = 'release-tool' if with_tool else 'followup'
    request = dict(instructions='Follow each user request in turn.',
                   input='Describe in three sentences how to keep project release notes.')
    steer = 'What is 20 plus 22? Answer only with the number.'
    if with_tool:
        request.update(input='Call read_release_record with {} to read the device release.',
                       tool_choice={'type': 'function', 'name': TOOL['name']},
                       tools=[TOOL], parallel_tool_calls=False)
        steer = 'Use the returned release revision in your final answer.'
    parent = start(connection, journal, lane, request, steer)
    accepted_id = child = None
    parent_completed = pending = None
    record_sha = answer = None
    for _ in range(500):
        event = receive(connection, journal, lane)
        kind = event['type']
        if kind == 'response.steer.accepted':
            assert accepted_id is None and parent_completed is None
            accepted_id = event['steer']['id']
            assert accepted_id
            control(event, kind, parent, accepted_id)
        elif kind == 'response.completed':
            response = event['response']
            if response['id'] == child:
                assert parent_completed and accepted_id
                answer = ''.join(part.get('text', '') for item in response['output']
                                 if item['type'] == 'message' for part in item['content'])
                expected = config['revision'] if with_tool else 42
                assert re.search(rf'(?<!\d){expected}(?!\d)', answer), (expected, answer)
                break
            assert response['id'] == parent and accepted_id and parent_completed is None, event
            parent_completed = response
        elif kind == 'response.steer.pending':
            assert with_tool and parent_completed and pending is None
            control(event, kind, parent, accepted_id)
            assert event['reason'] == 'waiting_for_required_input'
            calls = [item for item in parent_completed['output'] if item['type'] == 'function_call']
            assert len(calls) == 1 and calls[0]['name'] == TOOL['name']
            assert json.loads(calls[0]['arguments']) == {}
            call_id = calls[0]['call_id']
            assert event['required_input'] == [{
                'type': 'function_call_output', 'call_id': call_id, 'name': TOOL['name']}]
            record = Path(config['record']).read_bytes()
            revision = json.loads(record)['state']['policy']['revision']
            assert revision == config['revision']
            record_sha = hashlib.sha256(record).hexdigest()
            pending = call_id
            connection.response.create(
                **CREATE, stream_id=lane, previous_response_id=parent,
                instructions='Return only the publication_revision from the saved tool result.',
                tools=[TOOL], tool_choice='none', input=[{
                    'type': 'function_call_output', 'call_id': call_id,
                    'output': json.dumps({'publication_revision': revision})}])
        elif kind == 'response.created':
            assert accepted_id and parent_completed and child is None
            assert not with_tool or pending
            assert event['response']['previous_response_id'] == parent
            child = event['response']['id']
        elif kind in ('error', 'response.failed', 'response.incomplete', 'response.steer.failed'):
            raise ValueError(('unexpected terminal', lane, event))
    assert child and answer
    return dict(parent=parent, steer_id=accepted_id, successor=child, call_id=pending,
                actual_tool_reads=int(with_tool), record_sha256=record_sha, answer=answer)


def main():
    config = json.load(sys.stdin)
    out = Path(config['out'])
    tls = dict(ssl=ssl.create_default_context(cafile=config['certificate']),
               proxy=None, open_timeout=5, close_timeout=3)
    journal = []
    try:
        with openai.OpenAI(base_url=config['base'], api_key=config['key'],
                           timeout=50, max_retries=0) as client:
            with client.responses.connect(max_retries=0, websocket_connection_options=tls) as connection:
                tool = run(connection, journal, config, with_tool=True)
                automatic = run(connection, journal, config, with_tool=False)
            with client.responses.connect(max_retries=0, websocket_connection_options=tls) as connection:
                text = 'Keep this uncommitted user instruction.'
                connection.response.steer(previous_response_id=tool['parent'], input=text)
                failure = receive(connection, journal, None)
                assert failure['type'] == 'response.steer.failed' and failure['error']['code'] == 'response_not_found'
                assert failure['steer'] == {'previous_response_id': tool['parent'], 'input': text}
    finally:
        save(out / 'python-events.json', journal)
    save(out / 'python-result.json', dict(status='PASS', sdk=openai.__version__, tool=tool,
         automatic=automatic, revision=config['revision'], events=len(journal),
         client_creates=3, client_steers=3, automatic_creates=1))


if __name__ == '__main__':
    main()

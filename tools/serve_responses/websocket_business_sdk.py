"""Exercise a release-record tool through the official Python Responses socket."""
import asyncio
import hashlib
import json
from pathlib import Path
import re
import ssl
import sys

import openai
import websockets


TOOL = {
    'type': 'function',
    'name': 'read_release_record',
    'description': 'Read the device publication revision.',
    'strict': True,
    'parameters': {'type': 'object', 'properties': {}, 'required': [],
                   'additionalProperties': False},
}
CREATE = {'model': 'qwen3.8-flash-next', 'temperature': 0,
          'reasoning': {'effort': 'none'}, 'max_output_tokens': 128, 'store': False}


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n')


def as_json(event):
    return event.model_dump(mode='json', exclude_none=True, by_alias=True)


def completed(connection, lane, events):
    for _ in range(450):
        event = as_json(connection.recv())
        events.append(event)
        assert event.get('stream_id') == lane, (event['type'], event.get('stream_id'), lane)
        if event['type'] == 'response.completed':
            return event['response']
        if event['type'] in ('error', 'response.failed', 'response.incomplete'):
            raise ValueError(('unexpected terminal', event))
    raise RuntimeError('Response exceeded the bounded event count')


def tool_round_trip(options, socket_options, config, events):
    with openai.OpenAI(**options) as client, client.responses.connect(
        max_retries=0, websocket_connection_options=socket_options
    ) as connection:
        connection.response.create(**CREATE, stream_id='work', generate=False,
                                   input='This is a q4t release lookup session.')
        warm = completed(connection, 'work', events)
        assert warm['output'] == [] and warm['usage']['output_tokens'] == 0
        assert warm['usage']['input_tokens'] > 0

        connection.response.create(
            **CREATE, stream_id='work', previous_response_id=warm['id'],
            instructions='Call read_release_record with {} to obtain the real revision.',
            tools=[TOOL], tool_choice={'type': 'function', 'name': TOOL['name']},
            parallel_tool_calls=False, input='Please look up the actual device publication revision now.')
        first = completed(connection, 'work', events)
        calls = [item for item in first['output'] if item['type'] == 'function_call']
        assert len(calls) == 1 and calls[0]['name'] == TOOL['name']
        assert json.loads(calls[0]['arguments']) == {}

        # Execute only the real read requested by the model, then return its ID.
        record = Path(config['record']).read_bytes()
        revision = json.loads(record)['state']['policy']['revision']
        assert type(revision) is int and revision == config['revision']
        call_id = calls[0]['call_id']
        connection.response.create(
            **CREATE, stream_id='fork', previous_response_id=first['id'],
            instructions='Respond with only the numeric publication_revision from the returned tool result.',
            tools=[TOOL], tool_choice='none',
            input=[{'type': 'function_call_output', 'call_id': call_id,
                    'output': json.dumps({'publication_revision': revision})}])
        answer = completed(connection, 'fork', events)
        content = ''.join(part.get('text', '') for item in answer['output']
                          if item['type'] == 'message' for part in item['content'])
        assert re.search(rf'(?<!\d){revision}(?!\d)', content), (revision, content)
        assert first['previous_response_id'] == warm['id']
        assert answer['previous_response_id'] == first['id'] and answer['usage']['output_tokens'] > 0
        return dict(warm=warm['id'], tool_response=first['id'], fork=answer['id'],
                    call_id=call_id, tool_reads=1, revision=revision, answer=content,
                    warm_usage=warm['usage'], record_sha256=hashlib.sha256(record).hexdigest())


async def reconnect(options, socket_options, previous, events):
    async with openai.AsyncOpenAI(**options) as client, client.responses.connect(
        max_retries=0, websocket_connection_options=socket_options
    ) as connection:
        await connection.response.create(**CREATE, stream_id='reconnect',
                                         previous_response_id=previous, input='Check the prior.')
        missing = as_json(await asyncio.wait_for(connection.recv(), 25))
        events.append(missing)
        assert missing['type'] == 'error' and missing['status'] == 400, missing
        assert missing['error']['code'] == 'previous_response_not_found'
        assert missing['stream_id'] == 'reconnect'

        await connection.send({'type': 'response.create', 'stream_id': '',
                               'model': CREATE['model'], 'input': 'invalid lane'})
        invalid = as_json(await asyncio.wait_for(connection.recv(), 15))
        events.append(invalid)
        assert invalid['type'] == 'error' and invalid['error']['code'] == 'invalid_stream_id', invalid
        assert 'stream_id' not in invalid


def main():
    config = json.load(sys.stdin)
    output = Path(config['out'])
    options = dict(base_url=config['base'], api_key=config['key'], max_retries=0, timeout=40)
    socket_options = dict(ssl=ssl.create_default_context(cafile=config['certificate']),
                          proxy=None, open_timeout=5, close_timeout=3)
    events = []
    try:
        result = tool_round_trip(options, socket_options, config, events)
        asyncio.run(reconnect(options, socket_options, result['tool_response'], events))
    finally:
        save(output / 'python-events.json', events)
    save(output / 'python-result.json', dict(result, status='PASS', sdk=openai.__version__,
                                             websockets=websockets.__version__,
                                             creates=5, events=len(events)))


if __name__ == '__main__':
    main()

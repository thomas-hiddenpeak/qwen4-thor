"""Replay the measured client-tool calls, filled results and thread histories."""

import argparse
import asyncio
import hashlib
import io
import json
from pathlib import Path
import sys
import tarfile


def digest(data):
    return hashlib.sha256(data).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def archive_members(folder, receipt):
    raw = (folder / receipt['name']).read_bytes()
    require(digest(raw) == receipt['sha256'], 'changed tool capture')
    with tarfile.open(fileobj=io.BytesIO(raw), mode='r:gz') as archive:
        require(archive.getnames() == sorted(receipt['members']), 'unexpected capture members')
        members = {name: archive.extractfile(name).read() for name in archive.getnames()}
    require({name: digest(body) for name, body in members.items()} == receipt['members'],
            'changed HTTP body')
    return members


def verify_case(case, row, receipt, members):
    def body(name):
        return members[case + '/' + name]

    def events(name):
        return [json.loads(line[6:]) for line in body(name).splitlines() if line.startswith(b'data: ')]

    sdk = json.loads(body('sdk.json'))
    require(digest(body('sdk.json')) == row['sdk'] and sdk['sourceHash'] == receipt['registration_sha256'],
            'changed client or source receipt')
    expected = [('agent', 201), ('session', 200), ('browser-call', 200), ('browser-stream', 200),
                ('browser-history', 200), ('sdk-history', 200), ('foreign-history', 404)]
    require([(e['label'], e['status']) for e in sdk['exchanges']] == expected, 'HTTP exchanges')
    for exchange in sdk['exchanges']:
        raw = body(exchange['label'] + '.wire')
        require(digest(raw) == exchange['saved_sha256'], 'saved body')
        if exchange['label'] == 'session':
            require(not exchange['saved_original'] and json.loads(raw)['credential_issued'],
                    'credential-free session receipt')
        else:
            require(exchange['saved_original'] and digest(raw) == exchange['response_sha256'],
                    'original response bytes')
    first, second = events('browser-call.wire'), events('browser-stream.wire')
    call, = [e['item'] for e in first if e['type'] == 'thread.item.done' and
             e['item']['type'] == 'client_tool_call']
    updated, = [e['item'] for e in second if e['type'] == 'thread.item.replaced']
    final, = [e['item'] for e in second if e['type'] == 'thread.item.done' and
              e['item']['type'] == 'assistant_message']
    revision = receipt['registration_revision']
    require(call['name'] == 'read_release' and call['arguments'] == {} and
            call['status'] == 'pending' and sdk['tool_executions'] == row['tool_executions'] == 1,
            'unexpected tool invocation')
    require(updated['call_id'] == call['call_id'] == sdk['call'] and
            updated['id'] == call['id'] == sdk['call_item'] and updated['status'] == 'completed' and
            updated['output'] == {'revision': revision}, 'uncorrelated tool result')
    require(final['thread_id'] == call['thread_id'] == updated['thread_id'] == sdk['thread'] and
            final['id'] == sdk['item'] and [p['text'] for p in final['content']] == [str(revision)] and
            sdk['answer'] == row['answer'] == str(revision), 'wrong final answer')
    browser = {item['id']: item for item in json.loads(body('browser-history.wire'))['data']}
    admin = {item['id']: item for item in json.loads(body('sdk-history.wire'))['data']}
    public = json.loads(body('public-events.json'))
    require(browser[call['id']] == updated and browser[final['id']] == final and
            admin[final['id']]['content'] == final['content'] and
            admin[call['id']]['call_id'] == call['call_id'] and
            json.loads(admin[call['id']]['output']) == updated['output'], 'thread history mismatch')
    require(json.loads(body('foreign-history.wire'))['error']['code'] == 'object_not_found',
            'foreign thread disclosure')
    require(public['thread'] == sdk['thread'] and public['item'] == final['id'] and
            (len(first), len(second)) == (row['browser_call_frames'], row['followup_frames']),
            'projection identity or frame count')
    return first, second, public


async def main(directory, official, managed=False):
    filename = 'managed.json' if managed else 'qualified-tools.json'
    receipt = json.loads((directory / filename).read_bytes())
    expected = {'primary', 'fallback'} if managed else {'primary-primary', 'primary-light', 'fallback-primary'}
    require(set(receipt['cases']) == expected, 'unexpected program or capacity cases')
    members = archive_members(directory, receipt['archive'])
    if official:
        sys.path.insert(0, str(official.resolve(strict=True)))
        sys.path.insert(0, str(directory))
        import chatkit.agents
        from chatkit.types import ThreadStreamEvent
        from openai.types.responses import ResponseStreamEvent
        from pydantic import TypeAdapter
        from replay import project
        from replay_http import browser_message

        pinned = json.loads((directory / 'terminal.json').read_bytes())['reference']['converter_sha256']
        require(digest(Path(chatkit.agents.__file__).read_bytes()) == pinned, 'changed official converter')
        stream, responses = TypeAdapter(ThreadStreamEvent), TypeAdapter(ResponseStreamEvent)
    matched = 0
    for case, row in receipt['cases'].items():
        first, second, public = verify_case(case, row, receipt, members)
        if official:
            for event in first + second:
                stream.validate_json(json.dumps(event), strict=True)
            actual = browser_message(second, public['item'])
            expected = await project(public['events'], responses)
            require(actual == expected, case + ' differs from official projection')
            matched += len(actual)
    print(f'{len(receipt["cases"])} correlated read_release calls, revision {receipt["registration_revision"]}')
    if official:
        print(f'{matched} assistant frames matched the official converter')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('official_chatkit_source', nargs='?', type=Path)
    parser.add_argument('--managed', action='store_true')
    args = parser.parse_args()
    asyncio.run(main(Path(__file__).resolve().parent, args.official_chatkit_source, args.managed))

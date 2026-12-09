"""Replay the measured client-tool calls, filled results and thread histories."""

import argparse
import hashlib
import io
import json
from pathlib import Path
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


def matches_revision(text, revision):
    pairs = json.loads(text, object_pairs_hook=lambda items: items)
    return (isinstance(pairs, list) and len(pairs) == 1 and
            isinstance(pairs[0], tuple) and pairs[0][0] == 'revision' and
            type(pairs[0][1]) is int and pairs[0][1] == revision)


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
            final['id'] == sdk['item'] and [p['text'] for p in final['content']] == [row['answer']] and
            sdk['answer'] == row['answer'], 'final text differs from original')
    mode = row.get('answer_mode', 'plain')
    if mode == 'schema':
        require(matches_revision(row['answer'], revision) and row['schema_valid'] is True,
                'schema answer differs from the actual tool result')
        schema = {'type': 'object', 'properties': {'revision': {'type': 'integer'}},
                  'required': ['revision'], 'additionalProperties': False}
        agent = json.loads(body('agent.wire'))
        require(sdk['schema'] == schema and agent['text']['format'] == {'type': 'json_schema', 'schema': schema},
                'different registered schema')
    elif mode == 'original_failed_text':
        require(row['answer'] == f'{revision}\n\n</q4t_reasoning>\n\n{revision}'
                and row['single_integer_exact'] is False,
                'original nonconforming text differs')
    else:
        require(mode == 'plain', 'unknown answer contract')
        words = row['answer'].split()
        require(bool(words) and all(word == str(revision) for word in words), 'wrong release value')
        require(row['revision_occurrences'] == len(words) and
                row['single_integer_exact'] is (row['answer'] == str(revision)), 'incorrect exact-format outcome')
    browser = {item['id']: item for item in json.loads(body('browser-history.wire'))['data']}
    admin = {item['id']: item for item in json.loads(body('sdk-history.wire'))['data']}
    public = json.loads(body('public-events.json'))
    if mode == 'schema':
        native_format = {'type': 'json_schema', 'name': 'agent_output', 'strict': True, 'schema': schema}
        require(public.get('request_format') == public.get('response_format') == native_format,
                'registered schema differs from native request or response')
    require(browser[call['id']] == updated and browser[final['id']] == final and
            admin[final['id']]['content'] == final['content'] and
            admin[call['id']]['call_id'] == call['call_id'] and
            json.loads(admin[call['id']]['output']) == updated['output'], 'thread history mismatch')
    require(json.loads(body('foreign-history.wire'))['error']['code'] == 'object_not_found',
            'foreign thread disclosure')
    require(public['thread'] == sdk['thread'] and public['item'] == final['id'] and
            (len(first), len(second)) == (row['browser_call_frames'], row['followup_frames']),
            'projection identity or frame count')
    source = [e for e in public['events'] if e.get('item_id') == final['id']]
    text = ''.join(e['delta'] for e in source if e['type'] == 'response.output_text.delta')
    done = [e['text'] for e in source if e['type'] == 'response.output_text.done']
    require(text == row['answer'] and done == [text], 'stored native text differs')
    return first, second, public


def replay(directory, managed=False, original_failure=False):
    name = 'managed-plain-failure.json' if original_failure else 'managed.json' if managed else 'qualified-tools.json'
    receipt = json.loads((directory / name).read_bytes())
    if original_failure:
        expected = {'fallback'}
        require(receipt['status'] == 'FAIL' and receipt['primary_started'] is False,
                'original managed failure was reclassified')
    elif managed:
        expected = {'primary', 'fallback'}
        require(receipt['status'] == 'PASS', 'structured managed run failed')
    else:
        expected = {'primary-primary', 'primary-light', 'fallback-primary', 'fallback-light'}
    require(set(receipt['cases']) == expected, 'unexpected measured cases')
    members = archive_members(directory, receipt['archive'])
    for case, row in receipt['cases'].items():
        verify_case(case, row, receipt, members)
    key = 'schema_valid' if managed else 'single_integer_exact'
    valid = sum(row[key] for row in receipt['cases'].values())
    require(valid == receipt['schema_responses' if managed else 'exact_single_integer'], 'incorrect format total')
    return valid, len(expected)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument('--managed', action='store_true', help='check both structured service entries')
    selection.add_argument('--original-managed-failure', action='store_true', help='replay the failed free-text service entry')
    parser.add_argument('--require-exact', action='store_true', help='exit unsuccessfully on an answer-format failure')
    args = parser.parse_args()
    valid, total = replay(Path(__file__).resolve().parent, args.managed, args.original_managed_failure)
    contract = 'strict JSON' if args.managed else 'single-integer'
    print(f'{total} tool calls, {valid}/{total} exact {contract} answers.')
    if args.require_exact and valid != total:
        raise SystemExit(1)

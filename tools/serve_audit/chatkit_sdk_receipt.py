"""Verify the browser/management relationship in an exported ChatKit SDK transcript."""
import json
import re
from urllib.parse import parse_qsl

from .chatkit_business import LOOKUP, QUESTION
from .sdk_business_evidence import require


def verify_actor(record, sdk, revision, catalog):
    tid, session = record['thread'], record['session']
    require(record['sdk'] == sdk and record['revision'] == revision
            and tid.startswith('cthr_') and session.startswith('cksess_'), 'Incorrect ChatKit readback identity')
    key = record['call_id']
    require(isinstance(key, str) and key and record['answer_id'], 'Missing ChatKit generation identity')
    threads = '/v1/chatkit/threads'
    thread = threads + '/' + tid
    sessions = '/v1/chatkit/sessions'
    cancel = sessions + '/' + session + '/cancel'
    user = 'release-' + sdk
    rows = record['requests']
    order = [
        ('POST', sessions, 'owner', 200), ('GET', threads, 'owner', 200), ('GET', thread, 'owner', 200),
        ('GET', thread + '/items', 'owner', 200), ('GET', thread + '/items', 'owner', 200),
        ('GET', thread, 'peer', 404), ('POST', cancel, 'peer', 404), ('POST', cancel, 'owner', 200),
        ('DELETE', thread, 'owner', 200), ('GET', thread, 'owner', 404)]
    require([(r['method'], r['path'], r['role'], r['status']) for r in rows] == order,
            'Missing or out-of-order ChatKit operation')
    require(all(catalog.match(r, client=sdk) == (r['method'], r['schema']) and
                r['mime'] == 'application/json' and 'client_secret' not in r['reply'] for r in rows),
            'ChatKit response route or redaction differs')
    require(all(rows[i]['reply']['error']['code'] for i in (5, 6, 9)),
            'ChatKit ownership or deletion rejection lacks an error')
    values = [r['reply'] for r in rows]
    grant, cancelled = values[0], values[7]
    grant_hash = rows[0]['client_secret_sha256']
    require(re.fullmatch(r'[a-f0-9]{64}', grant_hash) and rows[7]['client_secret_sha256'] == grant_hash and
            (grant['id'], grant['user'], grant['status']) == (session, user, 'active') and
            cancelled == dict(grant, status='cancelled'), 'ChatKit revoked another grant')
    listed, stored, first, tail = values[1:5]
    require(listed['data'] == [stored] and stored['id'] == tid and stored['user'] == user,
            'ChatKit project and browser thread differ')
    question, tool = first['data']
    answer, = tail['data']
    require(first['has_more'] is True and first['first_id'] == question['id'] and first['last_id'] == tool['id']
            and tail['has_more'] is False and tail['first_id'] == tail['last_id'] == answer['id']
            and answer['id'] == record['answer_id'] and len({question['id'], tool['id'], answer['id']}) == 3,
            'ChatKit item cursor omitted or repeated messages')
    require(all(x['thread_id'] == tid for x in (question, tool, answer))
            and [x['type'] for x in (question, tool, answer)] ==
            ['chatkit.user_message', 'chatkit.client_tool_call', 'chatkit.assistant_message']
            and question['content'][0]['text'] == QUESTION and tool['name'] == LOOKUP
            and tool['call_id'] == key and tool['status'] == 'completed' and json.loads(tool['arguments']) == {}
            and json.loads(tool['output']) == {'publication_revision': revision}
            and answer['content'][0]['text'].strip() == str(revision), 'ChatKit business readback differs')
    require(values[8] == {'id': tid, 'object': 'chatkit.thread.deleted', 'deleted': True},
            'ChatKit did not delete the original thread')
    expected_queries = {1: [('limit', '1'), ('user', user)], 3: [('limit', '2'), ('order', 'asc')],
                        4: [('after', tool['id']), ('limit', '2'), ('order', 'asc')]}
    require(all(sorted(parse_qsl(r['query'], keep_blank_values=True, strict_parsing=True)) ==
                expected_queries.get(i, []) for i, r in enumerate(rows)), 'Incorrect ChatKit SDK cursor request')
    browser = record['browser']
    require([(r['action'], r['status'], r['mime']) for r in browser] == [
        ('threads.create', 200, 'text/event-stream'), ('threads.add_client_tool_output', 200, 'text/event-stream'),
        ('threads.add_client_tool_output', 409, 'application/json'), ('threads.get_by_id', 401, 'application/json')],
        'Missing browser generation, duplicate result rejection, or revocation')
    require(all(r['method'] == 'POST' and r['path'] == '/v1/chatkit'
                and re.fullmatch(r'[a-f0-9]{64}', r['sha256']) for r in browser),
            'Missing browser response digest')
    traces = [r['trace'] for r in rows + browser]
    require(len(traces) == len(set(traces)) and all(traces), 'Duplicate or missing ChatKit trace')
    return rows

"""Ask the model to read two different installed skill files across a service handoff."""
import base64
from contextlib import contextmanager, nullcontext
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import zipfile

from .agent_registry_business import MODEL, projection, reader
from .environment_sdk_business import WorkspaceClient
from .environment_stream_business import check as check_stream, subscription
from .producer_sdk_evidence import require
from .sdk_business_evidence import Catalog
from . import vector_file_handoff as releases


SDK = 'node-7.47.0'
LIMIT = {'primary': 14, 'light': 11}
FILES = {'primary': 'references/release.json', 'light': 'references/successor.json'}
SUCCESSOR = releases.SOURCE.parents[1] / 'serve-vector-file-filters-20261130/delivery.json'
NAME = 'release-reader'
DESCRIPTION = 'Look up the publication revision in an installed project release record.'
MANIFEST = ('---\nname: ' + NAME + '\ndescription: ' + DESCRIPTION +
            '\n---\nRead the requested file in references/ to find its publication revision.\n')


def documents():
    successor = json.loads(SUCCESSOR.read_bytes())['publication']
    encoded = (json.dumps(successor, indent=2) + '\n').encode()
    require(successor['publication_revision'] == 632 and len(encoded) == 493 and
            hashlib.sha256(encoded).hexdigest() == '75b820a98a43e6059e46163f99dd2aa8eb4435b259771d1e3323aa33bdece9ae',
            'Successor release record changed')
    return {'primary': releases.source_document(), 'light': encoded}


def archive(docs):
    data = io.BytesIO()
    entries = [('SKILL.md', MANIFEST.encode()), *((FILES[role], docs[role]) for role in FILES)]
    with zipfile.ZipFile(data, 'w') as writer:
        for path, value in entries:
            entry = zipfile.ZipInfo(NAME + '/' + path, (2026, 11, 30, 0, 0, 0))
            writer.writestr(entry, value, compress_type=zipfile.ZIP_DEFLATED)
    return data.getvalue()


def registry(client, op, *, ident=None, content=None, status=200):
    verb = {'create': 'POST', 'retrieve': 'GET', 'delete': 'DELETE'}[op]
    route = '/skills' if ident is None else '/skills/{skill_id}'
    command = dict(resource='skills', op=op, ident=ident, expected_error=status if status >= 400 else None)
    body = None
    if content is not None:
        command['archive'] = base64.b64encode(content).decode('ascii')
        body = dict(field='files', filename=NAME+'.zip', mime='application/zip', bytes=len(content),
                    sha256=hashlib.sha256(content).hexdigest())
    packet = client.exchange(command)
    raw = packet['wire']
    require((raw['method'], raw['path'], raw['role'], raw['query'], raw['mime'], raw['status'], raw['body']) ==
            (verb, '/v1' + route.format(skill_id=ident), 'owner', '', 'application/json', status, body) and
            client.catalog.match(raw, client=SDK) == (verb, route), 'Skill registry request differs')
    require(raw['trace'] and raw['trace'] not in client.traces and
            packet['projection'] == projection(None if status >= 400 else raw['reply']),
            'Skill registry response or request identifier differs')
    if status >= 400:
        require(raw['reply']['error']['message'], 'Missing skill has no error')
    client.traces.add(raw['trace'])
    client.rows.append(dict(raw, schema=route, sdk_projection=packet['projection']))
    return raw['reply']


def warm(client, docs):
    source = registry(client, 'create', content=archive(docs))
    sid = source['id']
    require(sid.startswith('skill_') and (source['name'], source['description'], source['default_version']) ==
            (NAME, DESCRIPTION, '1'), 'Uploaded archive manifest or version differs')
    client.ids['skill_id'] = sid
    ref = dict(type='skill_reference', skill_id=sid)
    template = client.call('templates', 'create', dict(name='Project release lookup', skills=[ref]), status=201)
    client.ids['environment_template_id'] = template['id']
    request = dict(environment=dict(type='openai_hosted', environment_template_id=template['id']))
    env = client.call('environments', 'create', request, status=201)
    client.ids['environment_id'] = env['id']
    expected = [dict(ref, version='1', name=NAME, description=DESCRIPTION)]
    require(env['status'] == 'ready' and env['skills'] == expected, 'Warm workspace resolved a different skill')
    require(client.call('templates', 'delete') == dict(id=template['id'], object='agent.environment.template.deleted',
            deleted=True) and registry(client, 'delete', ident=sid) == dict(id=sid, object='skill.deleted', deleted=True),
            'Deleting the source registry or template failed')
    registry(client, 'retrieve', ident=sid, status=404)
    client.call('environments', 'retrieve', role='peer', status=404)
    require(client.call('environments', 'retrieve') == env, 'Source deletion changed the mounted workspace')
    return expected


def prompt(role):
    return ('Open ' + FILES[role] + ' from the installed release-reader skill using its read tool. '
            'Reply only with the integer value of publication_revision in that file.')


def check_turn(role, data, items, stream, turn):
    """Pair each durable read with the received function-call event and its input result."""
    raw = base64.b64decode(stream['sse_base64'], validate=True)
    events = [json.loads(line[6:]) for line in raw.splitlines() if line.startswith(b'data: ')]
    owned = [i for i in items if i['turn_id'] == turn]
    calls = [i for i in owned if i['type'] == 'function_call']
    outputs = [i for i in owned if i['type'] == 'function_call_output']
    require(1 <= len(calls) <= 4 and len(calls) == len(outputs) and
            len({i['call_id'] for i in calls}) == len(calls) and
            {i['call_id'] for i in calls} == {i['call_id'] for i in outputs},
            'Stored calls and results do not pair uniquely within this turn')
    messages = [i for i in owned if i['type'] == 'message']
    asked = [c['text'] for i in messages if i['role'] == 'user' for c in i['content'] if c['type'] == 'input_text']
    answer = [c['text'].strip() for i in messages if i['role'] == 'assistant' for c in i['content']
              if c['type'] == 'output_text']
    require(asked == [prompt(role)] and answer == [str(json.loads(data)['publication_revision'])],
            'Durable question or model answer differs from the requested file')
    matched = []
    for call in calls:
        ident = call['call_id']
        result = next(i for i in outputs if i['call_id'] == ident)
        events_for_call = [(n,e) for n,e in enumerate(events) if e.get('item', {}).get('call_id') == ident]
        done = [(n,e) for n,e in events_for_call if e['type'] == 'agent.session.turn.item.done' and e['item'] == call]
        fed = [(n,e) for n,e in events_for_call if e['type'] == 'agent.session.turn.item.added' and e['item'] == result]
        require(len(done) == len(fed) == 1 and done[0][0] < fed[0][0] and
                isinstance(done[0][1]['output_index'], int) and fed[0][1].get('output_index') is None and
                not any(e['item']['type'] == 'function_call_output' and e['type'].endswith('.done')
                        for _, e in events_for_call), 'Streamed call and tool-result input differ from stored items')
        args = call['arguments']
        require(call['name'] == 'read_skill_file' and call['status'] == result['status'] == 'completed',
                'Unexpected operation or incomplete native tool result')
        if args.get('action') == 'read' and args.get('path') == FILES[role]:
            value = json.loads(result['output']) if isinstance(result['output'], str) else result['output']
            require(args.get('skill') == 0 and value['path'] == FILES[role] and value['offset'] == 0 and
                    value['encoding'] == 'utf-8' and value['size_bytes'] == len(data) and
                    value['content'].encode() == data, 'Native result differs from the archived release bytes')
            matched.append(ident)
    require(matched, 'The model did not read the requested release file')
    return matched


def snapshot(client):
    items = client.call('items', 'list', dict(order='asc', limit=100))
    turns = client.call('turns', 'list', dict(limit=100))
    require(not items['has_more'] and not turns['has_more'], 'Session history exceeded its first page')
    return items['data'], turns['data']


def scenario(role, docs, previous, exchange, listen, catalog):
    require(role in LIMIT and (role == 'primary') == (previous is None), 'Invalid hosted skill phase')
    client = WorkspaceClient(SDK, exchange, catalog)
    if previous is None:
        skills = warm(client, docs)
        env = client.ids['environment_id']
        session = client.call('sessions', 'create', dict(agent=dict(model=MODEL, reasoning=dict(effort='none')),
                              environment=dict(type='openai_hosted', environment_id=env)), status=201)
        client.ids['session_id'] = session['id']
        require(session['status'] == 'idle' and session['environment']['id'] == env and
                session['environment']['skills'] == skills, 'Session did not attach the installed workspace')
        old_items, old_turns = [], []
    else:
        client.ids.update(previous['ids'])
        client.traces.update(r['trace'] for r in previous['exchanges'])
        registry(client, 'retrieve', ident=client.ids['skill_id'], status=404)
        session = client.call('sessions', 'retrieve')
        require(session['id'] == client.ids['session_id'] and session['status'] == 'idle' and
                session['environment']['id'] == client.ids['environment_id'] and
                session['environment']['skills'] == previous['skills'], 'Reopened session lost its installed skill')
        skills = session['environment']['skills']
        client.call('sessions', 'retrieve', role='peer', status=404)
        old_items, old_turns = snapshot(client)
        require(old_items == previous['items'] and old_turns == previous['turns'],
                'Previously completed turn or tool result changed after restart')
    sid = client.ids['session_id']
    question = prompt(role)
    require(all(str(json.loads(doc)['publication_revision']) not in question+MANIFEST+DESCRIPTION
                for doc in docs.values()), 'The request disclosed a release answer')
    event = dict(type='agent.session.input.message', input=[dict(role='user', content=[dict(type='input_text', text=question)])])
    with listen(sid) as finish:
        client.call('events', 'create', dict(events=[event]), status=202)
        stream, turn = check_stream(finish(), SDK, sid, str(json.loads(docs[role])['publication_revision']), catalog)
        require(stream['trace'] not in client.traces, 'Subscription reused an existing request identifier')
        client.traces.add(stream['trace'])
        client.rows.append(stream)
    require(client.call('sessions', 'retrieve')['status'] == 'idle', 'Session failed to return to idle')
    items, turns = snapshot(client)
    new_turns = [v for v in turns if v['id'] == turn and v['session_id'] == sid and v['status'] == 'completed']
    require(len(new_turns) == 1 and [v for v in turns if v['id'] != turn] == old_turns and
            [i for i in items if i['turn_id'] != turn] == old_items and
            all(t['id'] != turn for t in old_turns), 'New turn replaced or changed an earlier result')
    reads = check_turn(role, docs[role], items, stream, turn)
    if previous:
        require(client.call('sessions', 'delete') == dict(id=sid, object='agent.session.deleted', deleted=True),
                'Final session deletion failed')
    require(len(client.rows) == LIMIT[role], 'Hosted skill request count differs')
    return dict(sdk=SDK, role=role, ids=client.ids, skills=skills, turn=turn, matched_reads=reads, items=items,
                turns=turns, document_sha256=hashlib.sha256(docs[role]).hexdigest(), exchanges=client.rows)


def check(record, role, docs, previous=None):
    rows = iter(record['exchanges'])

    def exchange(_=None):
        row = dict(next(rows))
        return dict(projection=row.pop('sdk_projection'), wire={k:v for k,v in row.items() if k != 'schema'})

    reviewed = scenario(role, docs, previous, exchange, lambda _: nullcontext(exchange), Catalog.published())
    require(next(rows, None) is None and reviewed == record, 'Hosted skill receipt differs on replay')


@contextmanager
def sdk_exchange(sdk_root, config, errors):
    script = Path(__file__).with_name('hosted_skill_registry.mjs')
    env = dict(os.environ, NODE_EXTRA_CA_CERTS=config['certificate'])
    env.pop('NODE_TLS_REJECT_UNAUTHORIZED', None)
    with reader(SDK, sdk_root, config, errors) as send:
        def exchange(cmd):
            if cmd.get('resource') == 'skills':
                payload = dict(cmd, base=config['base'], owner=config['owner'], version=SDK.split('-', 1)[1])
                child = subprocess.run(['node', script, sdk_root], input=json.dumps(payload).encode(),
                                       stdout=subprocess.PIPE, stderr=errors, env=env, timeout=25, check=True)
                packet = json.loads(child.stdout)
            else:
                packet = send(cmd)
            return dict(wire=packet['wire'], projection=projection(packet['parsed']))

        yield exchange


def execute(out, role, sdk_root, base, owner, peer, certificate, docs, previous=None):
    config = dict(base=base, owner=owner, peer=peer, certificate=str(certificate))
    with (out/'hosted-skill-wire.jsonl').open('x') as wire, (out/'hosted-skill-handoff.stderr').open('ab') as errors:
        def observe(packet):
            wire.write(json.dumps(packet, ensure_ascii=False, separators=(',', ':')) + '\n')
            wire.flush()
            return packet

        @contextmanager
        def listen(sid):
            with subscription(SDK, sdk_root, config, sid, errors) as finish:
                yield lambda: observe(finish())

        with sdk_exchange(sdk_root, config, errors) as exchange:
            return scenario(role, docs, previous, lambda cmd: observe(exchange(cmd)), listen, Catalog.published())

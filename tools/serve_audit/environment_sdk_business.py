"""Verify a release record across an Agent template, environment and attached session."""
import base64
from contextlib import nullcontext
import hashlib
import json
from urllib.parse import parse_qsl

from .agent_registry_business import GENERIC, METHODS, MODEL, projection, reader
from .environment_stream_business import check as check_stream, subscription
from .producer_sdk_evidence import require


ROUTES = {
    'templates': '/agents/environments/templates',
    'environments': '/agents/environments',
    'environment_files': '/agents/environments/{environment_id}/files',
    'sessions': '/agents/sessions',
    'events': '/agents/sessions/{session_id}/events',
    'items': '/agents/sessions/{session_id}/items',
    'turns': '/agents/sessions/{session_id}/turns',
}
IDS = {'templates': 'environment_template_id', 'environments': 'environment_id',
       'sessions': 'session_id'}
DOCUMENT_SHA256 = '0b9d663e64c91be4a655f0d9dd18c3d485120baf18250e6e8f2923377438ad63'
RECORD = '/workspace/records/release.json'
NOTES = '/workspace/records/verification.txt'


class WorkspaceClient:
    def __init__(self, sdk, exchange, catalog, contract=None):
        self.sdk = sdk
        self.exchange = exchange
        self.catalog = catalog
        self.contract = contract
        self.rows = []
        self.traces = set()
        self.ids = {}

    def call(self, resource, op, fields=None, *, role='owner', status=200):
        fields = fields or {}
        keyed = op in ('retrieve', 'update', 'delete')
        pattern = ROUTES[resource]
        if keyed:
            pattern += '/{' + IDS[resource] + '}'
        path = pattern.format_map(self.ids)
        verb = METHODS[op]
        cmd = dict(resource=resource, op=op, role=role, fields=fields, path=path, verb=verb,
                   ident=self.ids[IDS[resource]] if keyed else None, **self.ids)
        if status >= 400:
            cmd['expected_error'] = status
        result = self.exchange(cmd)
        raw = result['wire']
        label = f'{self.sdk} {resource}.{op}'
        require((raw['method'], raw['path'], raw['status'], raw['mime'], raw['role'], raw['beta']) ==
                (verb, '/v1' + path, status, 'application/json', role, 'agents=v1'),
                f'{label} endpoint, tenant, negotiation or HTTP status differs')
        expected_query = sorted((k, str(v)) for k, v in fields.items()) if verb == 'GET' else []
        require(sorted(parse_qsl(raw['query'], strict_parsing=True, keep_blank_values=True)) == expected_query and
                raw['body'] == (fields if verb == 'POST' else None), f'{label} request parameters differ')
        require(raw['trace'] and raw['trace'] not in self.traces, f'{label} request ID missing or reused')
        self.traces.add(raw['trace'])
        require(self.catalog.match(raw, client=self.sdk) == (verb, pattern), f'{label} unexpected operation')
        body = raw['reply']
        if status == 202:
            require(body is None and raw['body_bytes'] == 0, 'Accepted event response has a payload')
            if self.contract:
                require(self.contract.document['paths'][pattern]['post']['responses']['202'].get('content') is None,
                        'Official accepted-event response now declares a body')
        elif self.contract:
            require(self.contract.check(raw, body, client=self.sdk) == (verb, pattern, 'operation'),
                    f'{label} reply failed the official schema')
        if status >= 400:
            require(isinstance(body['error']['message'], str) and body['error']['message'],
                    f'{label} error has no message')
        require(result['projection'] == projection(None if status >= 400 else body),
                f'{label} SDK projection differs from HTTP')
        self.rows.append(dict(raw, schema=pattern, sdk_projection=result['projection']))
        return body

    def warm(self, document):
        require(hashlib.sha256(document).hexdigest() == DOCUMENT_SHA256, 'Release record digest differs')
        revision = json.loads(document)['publication_revision']
        source = dict(type='inline', path=RECORD, data=base64.b64encode(document).decode('ascii'))
        name = f'q4t release {revision} / {self.sdk}'
        public = dict(type='inline', path=RECORD, size_bytes=len(document))
        templ = self.call('templates', 'create', dict(name=name, files=[source]), status=201)
        self.ids['environment_template_id'] = templ['id']
        require(templ['object'] == 'agent.environment.template' and templ['files'] == [public] and
                templ['name'] == name and templ['network']['access'] == 'disabled' and
                self.call('templates', 'retrieve') == templ, 'Template lost the release record')
        self.call('templates', 'retrieve', role='peer', status=404)
        require(templ in self.call('templates', 'list', dict(order='desc', limit=100))['data'],
                'Owner did not list the release template')
        changed = self.call('templates', 'update', dict(name=name + ' verified'))
        require(changed['id'] == templ['id'] and changed['name'] == name + ' verified' and
                changed['files'] == [public], 'Renaming changed the record or template identity')
        warm = self.call('environments', 'create', dict(environment=dict(
            type='openai_hosted', environment_template_id=templ['id'])), status=201)
        self.ids['environment_id'] = warm['id']
        file, = warm['files']
        require(warm['object'] == 'agent.environment' and warm['status'] == 'ready' and
                warm['type'] == 'openai_hosted' and file['id'] and file == dict(public, id=file['id']),
                'Warm workspace has wrong state or copied record metadata')
        require(self.call('environments', 'retrieve') == warm and
                warm in self.call('environments', 'list', dict(type='openai_hosted', limit=100))['data'],
                'Workspace listed under a different owner or with different metadata')
        self.call('environments', 'retrieve', role='peer', status=404)
        self.call('environment_files', 'list', status=409)
        deleted = self.call('templates', 'delete')
        require(deleted == dict(id=templ['id'], deleted=True, object='agent.environment.template.deleted'),
                'Template deletion was not acknowledged')
        self.call('templates', 'retrieve', status=404)
        require(self.call('environments', 'retrieve') == warm, 'Deleting the template changed its warm copy')
        return warm

    def attached(self, warm, document, listen):
        binding = dict(type='openai_hosted', environment_id=warm['id'])
        request = dict(agent=dict(model=MODEL, reasoning=dict(effort='none')), environment=binding)
        self.call('sessions', 'create', request, role='peer', status=404)
        session = self.call('sessions', 'create', request, status=201)
        self.ids['session_id'] = session['id']
        require(session['status'] == 'idle' and session['environment']['id'] == warm['id'] and
                session['environment']['files'] == warm['files'] and
                self.call('environments', 'retrieve')['status'] == 'connected', 'Workspace attachment failed')
        receipt = hashlib.sha256(document).hexdigest().encode()
        written = self.call('environment_files', 'create', dict(
            type='inline', path=NOTES, data=base64.b64encode(receipt).decode('ascii')), status=201)
        require(written['path'] == NOTES and written['size_bytes'] == len(receipt), 'Wrong workspace write')
        page = self.call('environment_files', 'list', dict(path='/workspace/records', order='asc', limit=10))
        expected = {RECORD: len(document), NOTES: len(receipt)}
        require({f['path']: f['size_bytes'] for f in page['data']} == expected and len(page['data']) == 2,
                'Attached workspace file listing differs')
        self.call('environment_files', 'list', role='peer', status=404)
        # This message supplies the same release record that was placed in the workspace.
        revision = str(json.loads(document)['publication_revision'])
        prompt = ('Read this q4t release record. Reply only with the integer value of publication_revision.\n' +
                  document.decode('utf-8'))
        event = dict(type='agent.session.input.message', input=[
            dict(role='user', content=[dict(type='input_text', text=prompt)])])
        with listen(session['id']) as finish:
            self.call('events', 'create', dict(events=[event]), status=202)
            stream, turn = check_stream(finish(), self.sdk, session['id'], revision, self.catalog, self.contract)
            require(stream['trace'] not in self.traces, 'Subscription reused a JSON request ID')
            self.traces.add(stream['trace'])
            self.rows.append(stream)
        require(self.call('sessions', 'retrieve')['status'] == 'idle', 'Session is still active after idle')
        items = self.call('items', 'list')['data']
        texts = [c['text'].strip() for i in items if i.get('role') == 'assistant'
                 for c in i['content'] if c.get('type') == 'output_text']
        require(texts == [revision], 'Model returned a different release revision')
        turns = self.call('turns', 'list')['data']
        require(len(turns) == 1 and turns[0]['status'] == 'completed' and turns[0]['id'] == turn,
                'Turn history differs from the live subscription')
        require(self.call('sessions', 'delete') == dict(id=session['id'], object='agent.session.deleted',
                deleted=True), 'Session deletion was not acknowledged')
        require(self.call('environments', 'retrieve')['status'] == 'disconnected', 'Last session did not detach')
        self.call('environment_files', 'list', status=409)
        return revision


def scenario(sdk, document, exchange, catalog, *, attached, contract=None, listen=None):
    client = WorkspaceClient(sdk, exchange, catalog, contract)
    warm = client.warm(document)
    answer = client.attached(warm, document, listen) if attached else None
    require(len(client.rows) <= 42, 'Workspace SDK request bound exceeded')
    return dict(sdk=sdk, mode='generic' if sdk in GENERIC else 'resource', ids=client.ids,
                file_sha256=DOCUMENT_SHA256, answer=answer, requests=client.rows)


def exercise_actor(sdk, runtime, config, document, errors, contract, *, attached):
    with reader(sdk, runtime, config, errors) as send:
        def exchange(command):
            packet = send(command)
            return dict(wire=packet['wire'], projection=projection(packet['parsed']))
        return scenario(sdk, document, exchange, contract.catalog, attached=attached, contract=contract,
                        listen=lambda session: subscription(sdk, runtime, config, session, errors))


def verify_actor(actor, sdk, document, catalog, *, attached, contract=None):
    saved = iter(actor['requests'])

    def replay(_command=None):
        row = next(saved)
        return dict(wire={k: v for k, v in row.items() if k not in ('schema', 'sdk_projection')},
                    projection=row['sdk_projection'])

    rebuilt = scenario(sdk, document, replay, catalog, attached=attached, contract=contract,
                       listen=lambda _session: nullcontext(replay))
    require(next(saved, None) is None and rebuilt == actor, 'Extra, missing or modified workspace evidence')
    return rebuilt['requests']

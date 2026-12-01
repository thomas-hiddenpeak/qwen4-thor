"""Drive an installed OpenAI Python SDK and observe the Agent resource wire exchange."""
from contextlib import ExitStack
import json
import ssl
import sys
from typing import Any
from urllib.parse import urlsplit

import openai


def send(value):
    print(json.dumps(value), flush=True)


def main():
    cfg = json.loads(sys.stdin.readline())
    origin = urlsplit(cfg['base'])
    assert (origin.scheme, origin.hostname, origin.path) == ('https', '127.0.0.1', '/v1')
    assert openai.__version__ == cfg['version'] and cfg['owner'] != cfg['peer']
    roles = {'Bearer ' + cfg[role]: role for role in ('owner', 'peer')}
    observed = []

    def capture(response):
        req = response.request
        assert (req.url.scheme, req.url.host, req.url.port) == (origin.scheme, origin.hostname, origin.port)
        payload = response.read()
        observed.append(dict(method=req.method, path=req.url.path, query=req.url.query.decode('ascii'),
                             beta=req.headers.get('openai-beta'), role=roles[req.headers['authorization']],
                             body=json.loads(req.content) if req.content else None,
                             status=response.status_code, trace=response.headers['x-request-id'],
                             mime=response.headers['content-type'].split(';')[0], reply=json.loads(payload) if payload else None))
        if cfg.get('capture_sdk_headers'):
            observed[-1].update(lang=req.headers['x-stainless-lang'],
                                version=req.headers['x-stainless-package-version'])
        if cfg.get('capture_request_size'):
            observed[-1]['request_body_bytes'] = len(req.content)
        if response.status_code == 202:
            observed[-1]['body_bytes'] = len(payload)

    context = ssl.create_default_context(cafile=cfg['certificate'])
    with ExitStack() as stack:
        clients = {}
        for role in ('owner', 'peer'):
            http = openai.DefaultHttpxClient(verify=context, trust_env=False, follow_redirects=False,
                                             event_hooks={'response': [capture]})
            clients[role] = stack.enter_context(openai.OpenAI(api_key=cfg[role], base_url=cfg['base'],
                                                              http_client=http, max_retries=0,
                                                              timeout=cfg.get('timeout_seconds', 20)))
        assistants = cfg.get('family') == 'assistants'
        per_method = cfg.get('family') in ('project-review', 'public-method')
        native = assistants or hasattr(clients['owner'].beta, 'agents')
        mode = 'resource' if native else 'generic'
        send(dict(version=openai.__version__, mode='per-method' if per_method else mode))
        previous = None
        for line in sys.stdin:
            cmd = json.loads(line)
            api = clients[cmd['role']]
            op, fields = cmd['op'], cmd['fields']
            accessor = None
            try:
                if per_method:
                    target = api
                    for segment in cmd['resource_path']:
                        target = getattr(target, segment, None)
                    method = getattr(target, op, None)
                    accessor = 'resource' if callable(method) else 'generic'
                    if callable(method):
                        args = [cmd['ident']] if cmd['ident'] else []
                        result = method(*args, **fields)
                        parsed = (result.model_dump(mode='json', by_alias=True, exclude_unset=True)
                                  if result is not None else None)
                    else:
                        options = {'body': fields} if cmd['verb'] == 'POST' and not cmd.get('bodyless') else {}
                        parsed = getattr(api, cmd['verb'].lower())(
                            cmd['path'], cast_to=dict[str, Any], **options)
                elif native:
                    if assistants:
                        threads = api.beta.threads
                        target = {'assistants': api.beta.assistants, 'threads': threads, 'runs': threads.runs,
                                  'steps': threads.runs.steps, 'messages': threads.messages}[cmd['resource']]
                        args = [cmd['ident']] if cmd['ident'] else []
                        result = getattr(target, op)(*args, **cmd['parents'], **fields)
                    elif cfg.get('family') == 'session-history':
                        target = api.beta.agents.sessions
                        for attribute in cmd['resource_path']:
                            target = getattr(target, attribute)
                        result = getattr(target, op)(cmd['ident'], **cmd['parents'], **fields)
                    elif op == 'next_page':
                        assert previous.has_next_page()
                        result = previous.get_next_page()
                    else:
                        agents = api.beta.agents
                        resource = cmd.get('resource', 'agents')
                        if resource in ('environments', 'templates', 'environment_files', 'events', 'items'):
                            target = {'environments': agents.environments, 'templates': agents.environments.templates,
                                      'environment_files': agents.environments.files, 'events': agents.sessions.events,
                                      'items': agents.sessions.items}[resource]
                        else:
                            target = {'agents': agents, 'sessions': agents.sessions,
                                      'vaults': agents.vaults, 'credentials': agents.vaults.credentials,
                                      'automations': agents.automations, 'invocations': agents.automations.invocations,
                                      'turns': agents.sessions.turns, 'turn_items': agents.sessions.turns.items}[resource]
                        args = [cmd['ident']] if cmd['ident'] else []
                        if resource in ('credentials', 'invocations', 'turns'):
                            parent = {'credentials': 'vault_id', 'invocations': 'automation_id',
                                      'turns': 'session_id'}[resource]
                            if op in ('create', 'list'):
                                args = [cmd[parent]]
                            else:
                                fields = dict(fields, **{parent: cmd[parent]})
                        elif resource in ('environment_files', 'events', 'items'):
                            parent = 'environment_id' if resource == 'environment_files' else 'session_id'
                            args = [cmd[parent]]
                        elif resource == 'turn_items':
                            args = [cmd['turn_id']]
                            fields = dict(fields, session_id=cmd['session_id'])
                        result = getattr(target, op)(*args, **fields)
                    if op == 'list':
                        previous = result
                    parsed = (result.model_dump(mode='json', by_alias=True, exclude_unset=True)
                              if result is not None else None)
                else:
                    opts = {'headers': {'OpenAI-Beta': 'agents=v1'}}
                    if cmd['verb'] == 'GET':
                        opts['params'] = fields
                    kwargs = {'body': fields} if cmd['verb'] == 'POST' and not cmd.get('bodyless') else {}
                    result_type = type(None) if cmd.get('resource') == 'events' and op == 'create' else dict[str, Any]
                    parsed = getattr(api, cmd['verb'].lower())(cmd['path'], cast_to=result_type,
                                                               options=opts, **kwargs)
            except openai.APIStatusError as error:
                if not (per_method and cfg.get('capture_http_errors')) and not isinstance(
                        error, openai.NotFoundError) and error.status_code != cmd.get('expected_error'):
                    raise
                parsed = None
            assert len(observed) == 1
            packet = dict(parsed=parsed, wire=observed.pop())
            if per_method:
                packet['accessor'] = accessor
            send(packet)


if __name__ == '__main__':
    main()

"""Exercise the official Python client on either side of a managed service restart."""
from contextlib import ExitStack
import json
import sys
from urllib.parse import urlsplit

import openai
from openai.types.beta.agents.environments.environment_file import EnvironmentFile


def exercise(config):
    base = urlsplit(config['base'])
    if (base.scheme != 'http' or base.hostname != '127.0.0.1' or base.port is None
            or base.path != '/v1' or base.username or base.password or base.query or base.fragment):
        raise ValueError('Managed acceptance requires the private loopback gateway')
    rows = []
    mode = config['mode']
    budget = {'prepare': 2, 'restore': 5}[mode]

    def capture(client):
        def receive(response):
            request = response.request
            if (len(rows) >= budget or request.url.host != base.hostname or request.url.port != base.port
                    or request.headers.get('OpenAI-Beta') != 'agents=v1'):
                raise ValueError('Unexpected workspace request')
            rows.append(dict(client=client, method=request.method,
                             path=request.url.raw_path.decode('ascii'),
                             body=json.loads(request.content) if request.content else None,
                             status=response.status_code, response=json.loads(response.read()),
                             trace=response.headers['x-request-id']))
        return receive

    def expect_error(operation, kind):
        try:
            operation()
        except kind as error:
            if error.status_code != rows[-1]['status']:
                raise ValueError('SDK and HTTP status disagree') from error
        else:
            raise ValueError('Workspace access unexpectedly succeeded')

    def page_items(page, more):
        if page.has_next_page() is not more or not all(isinstance(x, EnvironmentFile) for x in page.data):
            raise ValueError('Unexpected typed SDK page')
        if [x.model_dump(exclude_unset=True) for x in page.data] != rows[-1]['response']['data']:
            raise ValueError('SDK and HTTP file entries disagree')

    with ExitStack() as stack:
        def client(name):
            transport = openai.DefaultHttpxClient(trust_env=False, follow_redirects=False,
                                                  event_hooks={'response': [capture(name)]})
            return stack.enter_context(openai.OpenAI(base_url=config['base'], api_key=config[name],
                timeout=25, max_retries=0, _strict_response_validation=True, http_client=transport))

        owner = client('alpha').beta.agents
        listing = dict(path='/workspace/records', order='asc', limit=1)
        if mode == 'prepare':
            session = owner.sessions.create(**config['session_body'])
            first = owner.environments.files.list(session.environment.id, **listing)
            page_items(first, True)
            saved = dict(session=session.id, environment=session.environment.id, cursor=first.next)
        else:
            saved = config['saved']
            env = saved['environment']
            continuation = dict(listing, page=saved['cursor'])
            page_items(owner.environments.files.list(env, **continuation), False)
            page_items(owner.environments.files.list(env, path='/workspace/empty'), False)
            expect_error(lambda: owner.environments.files.list(env, **dict(continuation, order='desc')),
                         openai.BadRequestError)
            peer = client('beta').beta.agents
            expect_error(lambda: peer.environments.files.list(env), openai.NotFoundError)
            deleted = owner.sessions.delete(saved['session'])
            if deleted.id != saved['session'] or deleted.deleted is not True:
                raise ValueError('SDK did not confirm deletion of the original session')

    if len(rows) != budget:
        raise ValueError('Incomplete workspace request sequence')
    return dict(mode=mode, sdk=openai.__version__, saved=saved, rows=rows)


if __name__ == '__main__':
    print(json.dumps(exercise(json.load(sys.stdin))))

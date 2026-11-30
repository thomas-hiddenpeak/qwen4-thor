"""Check the stock SDK's received Agent events against the actual TLS event stream."""
import base64
from contextlib import contextmanager
import json
import os
from pathlib import Path
import select
import subprocess

from .agent_registry_business import projection
from .producer_sdk_evidence import require


ROUTE = '/agents/sessions/{session_id}/events'


@contextmanager
def subscription(sdk, runtime, config, session, errors):
    language, version = sdk.split('-', 1)
    script = Path(__file__).with_name('environment_stream_reader.py')
    command = ([runtime, '-I', '-B', script] if language == 'python' else
               ['node', script.with_suffix('.mjs'), runtime])
    env = dict(os.environ, NODE_EXTRA_CA_CERTS=config['certificate'])
    env.pop('NODE_TLS_REJECT_UNAUTHORIZED', None)
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors, env=env) as child:
        def message(timeout):
            if not select.select([child.stdout], [], [], timeout)[0]:
                raise TimeoutError(f'{sdk} event subscription timed out')
            line = child.stdout.readline(4 << 20)
            require(line.endswith(b'\n'), f'{sdk} failed before its event subscription receipt')
            return json.loads(line)

        try:
            child.stdin.write(json.dumps(dict(base=config['base'], owner=config['owner'],
                              certificate=config['certificate'], version=version, session=session)).encode() + b'\n')
            child.stdin.close()
            trace = message(20)['listening']
            require(trace, 'Session subscription has no request ID')

            def finish():
                packet = message(45)
                require(packet['wire']['trace'] == trace, 'Event subscription trace changed after admission')
                return dict(wire=packet['wire'], projection=projection(packet['parsed']))

            yield finish
            require(child.wait(5) == 0, f'{sdk} event stream reader failed')
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(5)


def check(packet, sdk, session, revision, catalog, contract=None):
    wire = packet['wire']
    path = '/v1' + ROUTE.format(session_id=session)
    require((wire['method'], wire['path'], wire['query'], wire['role'], wire['beta'], wire['status'],
             wire['mime'], wire['body']) == ('GET', path, '', 'owner', 'agents=v1', 200, 'text/event-stream', None)
            and wire['trace'] and 'text/event-stream' in wire['accept'].split(', ') and
            catalog.match(wire, client=sdk) == ('GET', ROUTE), 'Agent subscription transport differs')
    raw = base64.b64decode(wire['sse_base64'], validate=True)
    require(0 < len(raw) <= 1 << 20, 'Agent subscription capture exceeds its bound')
    frames = raw.decode('utf-8').replace('\r\n', '\n').split('\n\n')
    require(not frames.pop(), 'Agent subscription contains an incomplete frame')
    events = []
    if contract:
        from jsonschema import Draft202012Validator
        media = contract.document['paths'][ROUTE]['get']['responses']['200']['content']['text/event-stream']
        validator = Draft202012Validator(contract.document).evolve(schema=media['schema'])
    for frame in frames:
        lines = [line.partition(': ') for line in frame.splitlines() if line and not line.startswith(':')]
        if not lines:
            continue
        require(len(lines) == 3 and {k for k, _, _ in lines} == {'data', 'event', 'id'} and
                all(sep for _, sep, _ in lines), 'Agent SSE is missing its data, type or identifier')
        fields = {k: v for k, _, v in lines}
        event = json.loads(fields['data'])
        require(event['event_id'] == fields['id'] and event['type'] == fields['event'] and
                event.get('session_id', event.get('session', {}).get('id')) == session,
                'Agent SSE data differs from its frame or session')
        if contract:
            validator.validate(event)
        events.append(event)
    require(0 < len(events) <= 256 and len({e['event_id'] for e in events}) == len(events) and
            packet['projection'] == projection(events), 'SDK Agent events differ from the received SSE')
    completed = [e for e in events if e['type'] == 'agent.session.turn.completed']
    require(len(completed) == 1 and events[-1]['type'] == 'agent.session.idle' and
            events[-1]['session']['status'] == 'idle' and sum(e['type'] == 'agent.session.idle' for e in events) == 1,
            'Agent turn did not terminate once before its idle session')
    turn = completed[0]['turn_id']
    require(turn and completed[0]['turn']['id'] == turn and completed[0]['turn']['status'] == 'completed'
            and all(not e.get('turn_id') or e['turn_id'] == turn for e in events),
            'Agent events belong to a different turn')
    text = ''.join(e['delta'] for e in events if e['type'] == 'agent.session.turn.output_text.delta')
    require(text.strip() == revision, 'Streamed release revision differs from the source record')
    return dict(wire, schema=ROUTE, sdk_projection=packet['projection']), turn

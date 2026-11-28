"""Qualify an owned workspace and its file cursor on each serving capacity."""
import base64
from pathlib import Path
from urllib.parse import urlencode

from tools.serve_recovery import profile_live_reuse as history, profile_record
from tools.serve_responses import environment_lifecycle_profiles as lifecycle
from tools.serve_service import package

ROOT = Path(__file__).resolve().parents[2]
KEY = 'environment_file_pages'
RECEIPT = 'environment-file-pages.json'
CALLS = 7
DIRECTORY = ROOT/'docs/evidence/serve-environment-file-pages-20261129'
PROOF = DIRECTORY/'device.json'
WIRE = DIRECTORY/'requests.json'
DOCUMENTS = (('LICENSE', '/workspace/records/license.txt', 17),
             ('README.md', '/workspace/records/readme.txt', 25))
SOURCES = (Path(__file__), PROOF, WIRE, *(ROOT/name for name, _, _ in DOCUMENTS))
SESSIONS = '/v1/agents/sessions'


def session_body():
    files = []
    for name, path, length in DOCUMENTS:
        with (ROOT/name).open('rb') as source:
            excerpt = source.read(length)
        package.require(len(excerpt) == length, 'Project file excerpt is incomplete')
        files.append(dict(type='inline', path=path, data=base64.b64encode(excerpt).decode('ascii')))
    return dict(agent=dict(model='qwen3.8-flash-next', reasoning=dict(effort='none')),
                environment=dict(type='openai_hosted', files=files))


def files_route(environment, **query):
    path = '/v1/agents/environments/' + environment + '/files'
    return path + '?' + urlencode(query) if query else path


def check_page(body, environment, documents, more):
    cursor = body.get('next')
    valid_cursor = isinstance(cursor, str) and bool(cursor) if more else cursor is None
    package.require(valid_cursor, 'Invalid continuation for the environment file page')
    expected = [dict(object='agent.environment.file', environment_id=environment, path=path,
                     size_bytes=size) for _, path, size in documents]
    package.require(package.same_json(body, dict(object='page', data=expected, next=cursor,
                                                 has_more=more)), 'Unexpected environment file page')
    return cursor


def open_workspace(call):
    session = call('POST', SESSIONS, session_body(), expected=201)
    sid, env = session['id'], session['environment']['id']
    package.require(sid.startswith('agent_session_') and env.startswith('environment_')
                    and session['status'] == 'idle', 'Expected an owned idle session')
    path = files_route(env, path='/workspace/records', order='asc', limit=1)
    cursor = check_page(call('GET', path), env, DOCUMENTS[:1], True)
    return dict(session=sid, environment=env, cursor=cursor)


def finish_workspace(call, saved):
    env, cursor = saved['environment'], saved['cursor']
    def continuation(order):
        return files_route(env, path='/workspace/records', order=order, limit=1, page=cursor)
    check_page(call('GET', continuation('asc')), env, DOCUMENTS[1:], False)
    check_page(call('GET', files_route(env, path='/workspace/empty')), env, (), False)
    bad = call('GET', continuation('desc'), expected=400)
    package.require(bad.get('error', {}).get('param') == 'page'
                    and bad['error'].get('code') == 'invalid_request', 'Changed-order cursor was accepted')
    foreign = call('GET', files_route(env), client='beta', expected=404)
    package.require(foreign.get('error', {}).get('code') == 'object_not_found' and 'data' not in foreign,
                    'Workspace owner isolation differs')
    deleted = call('DELETE', SESSIONS + '/' + saved['session'])
    package.require(package.same_json(deleted, dict(id=saved['session'], object='agent.session.deleted',
                                                  deleted=True)), 'Workspace cleanup differs')


def check(rows):
    package.require(len(rows) == CALLS, 'Incomplete workspace pagination sequence')
    iterator = iter(rows)
    def replay(method, path, body=None, *, client='alpha', expected=200):
        row = next(iterator)
        package.require((row['method'], row['path'], row['client'], row['status']) ==
                        (method, path, client, expected) and package.same_json(row['body'], body),
                        'Workspace request, owner, cursor or status differs')
        return row['response']
    saved = open_workspace(replay)
    finish_workspace(replay, saved)
    return saved


def business(stage):
    rows = []
    def call(method, path, body=None, *, client='alpha', expected=200):
        stage.budget(KEY)
        status, value = stage.api(method, path, client=client, body=body, openai_beta='agents=v1')
        rows.append(dict(method=method, path=path, client=client, body=body, status=status, response=value))
        package.save(stage.out/RECEIPT, rows)
        package.require(status == expected, f'Unexpected workspace HTTP status {status} for {method} {path}')
        return value
    stage.same_model()
    finish_workspace(call, open_workspace(call))
    check(rows)
    stage.same_model()


def prepare(out, build, deployment):
    proof = package.read(PROOF)
    package.require(proof['status'] == 'PASS' and proof['phase'] == 'candidate_native_tls'
                    and proof['candidate_engine'] == package.sha(build/'q4t')
                    and proof['ingress'] == package.sha(build/'q4t-ingress')
                    and proof['requests_sha256'] == package.sha(WIRE)
                    and proof['sdk_files']['correct_pages'] == 9 and proof['runtime']['requests'] == 18,
                    'Candidate workspace test does not match the selected engine')
    lifecycle.prepare_from_manifest(out, build, deployment, proof['predecessor_manifest'],
                                    history.VOICE_DELETION_REVIEWED, KEY, SOURCES)
    for name in ('primary', 'light'):
        path = out/name/'plan.json'
        plan = package.read(path)
        plan['limits'][KEY] = CALLS
        package.save(path, plan)


def verify(phase, plan, capabilities, current):
    proof = package.read(PROOF)
    prior_file = phase/'previous-profile.json'
    prior = profile_record.read(prior_file)
    change = plan[KEY]
    package.require(package.sha(prior_file) == change['previous'] == history.VOICE_DELETION_REVIEWED[plan['name']]
                    and plan['selected_sha256'] == change['release'] == proof['predecessor_manifest']
                    and plan['binary_sha256'] == proof['candidate_engine'] and plan['ingress_sha256'] == proof['ingress']
                    and package.same_json(dict(prior['capabilities'], protocol_source_sha256=change['protocol']), capabilities)
                    and package.same_json(prior['capacity'], plan['capacity'])
                    and all(package.sha(p) == plan['sources'][str(p.relative_to(ROOT))] for p in SOURCES),
                    'Workspace engine, capacity, source or predecessor differs')
    check(package.read(phase/RECEIPT))
    old = prior['business']['live']['evidence_sha256']
    package.require(history.VOICE_DELETION_RECEIPT in old, 'Missing predecessor voice acceptance')
    return {**{k:v for k,v in old.items() if k not in current}, RECEIPT:package.sha(phase/RECEIPT)}

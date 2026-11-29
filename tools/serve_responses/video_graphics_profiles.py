"""Qualify stored QuickTime alpha inputs across the two managed capacities."""
import json
from pathlib import Path
import time

from tools.serve_recovery import profile_live_reuse as reuse, profile_record
from tools.serve_responses import approval_identifiers_profiles as approvals
from tools.serve_responses import environment_lifecycle_profiles as lifecycle
from tools.serve_service import package


KEY = 'video_graphics_handoff'
RECEIPT = reuse.GRAPHICS_RECEIPT
ROOT = lifecycle.ROOT
DIRECTORY = ROOT / 'docs/evidence/serve-video-graphics-modes-20261129'
DEVICE = DIRECTORY / 'native-tls.json'
SEED = DIRECTORY / 'profile-seed.json'
SOURCES = (Path(__file__), Path(approvals.__file__), SEED, DEVICE)
CALLS = 6


def workflow(call, seed, previous):
    original, inline = seed['baseline_resources']
    parent = original['id']
    prefix = '/v1/responses/'
    expected = inline if previous is None else previous
    stored = call('GET', prefix + parent)
    package.require(package.same_json(original, stored), 'original uploaded response changed')
    for path, client in ((prefix + parent, 'beta'), ('/v1/files/' + seed['saved']['file'], 'alpha')):
        error = call('GET', path, client=client, expected=404)
        package.require(isinstance(error.get('error'), dict) and isinstance(error['error'].get('message'), str) and error['error']['message'],
                        'missing API error on inaccessible video history')
    restored = call('GET', prefix + expected['id'])
    package.require(package.same_json(restored, expected), 'restored video response changed')
    request = seed['reference_request']
    package.require(request['previous_response_id'] == parent, 'reference request has the wrong parent')
    current = call('POST', '/v1/responses', body=request)
    ident = current['id']
    package.require(isinstance(ident, str) and ident.startswith('resp_')
                    and ident not in (parent, expected['id'], inline['id'])
                    and current['previous_response_id'] == parent and current['status'] == 'completed',
                    'video continuation did not create a distinct completed response')
    parts = [p for item in current['output'] if item.get('type') == 'message' for p in item['content']]
    package.require(len(parts) == 1 and parts[0].get('type') == 'output_text'
                    and json.loads(parts[0]['text']) == seed['responses']['replay']['colors'],
                    'first frame after replay lost the transparent foreground')
    reread = call('GET', prefix + ident)
    package.require(package.same_json(reread, current), 'newly stored video answer changed')
    return reread


def check(rows, seed, previous=None):
    package.require(isinstance(rows, list) and len(rows) == CALLS, 'incomplete video handoff')
    pending = iter(rows)

    def replay(method, path, *, client='alpha', body=None, expected=200):
        row = next(pending)
        package.require((row['method'], row['path'], row['client'], row['status']) ==
                        (method, path, client, expected) and package.same_json(row['body'], body),
                        'request, owner or status differs from the video handoff')
        return row['response']

    return workflow(replay, seed, previous)


def preceding(phase, name, seed):
    if name == 'primary':
        return None
    package.require(name == 'light', 'unknown capacity role')
    return check(package.read(phase.parent/'primary'/RECEIPT), seed)


def business(stage):
    rows = []
    seed = package.read(SEED)
    previous = preceding(stage.out, stage.plan['name'], seed)

    def call(method, path, *, client='alpha', body=None, expected=200):
        stage.budget(KEY)
        status, result = stage.api(method, path, client=client, body=body, timeout=60)
        rows.append(dict(method=method, path=path, body=body, client=client, status=status, response=result))
        package.save(stage.out/RECEIPT, rows)
        package.require(status == expected, f'{method} {path} returned {status}')
        time.sleep(.21)
        return result

    stage.same_model()
    current = workflow(call, seed, previous)
    package.require(package.same_json(current, check(rows, seed, previous)), 'video receipt differs')
    stage.same_model()


def prepare(out, build, deployment, source):
    proof = package.read(DEVICE)
    seed = package.read(SEED)
    candidate = proof['candidate']
    predecessor = deployment/'build/service/manifest.json'
    package.require(proof['stage'] == 'NATIVE_TLS_BUSINESS_AND_OFFLINE_PIXELS_VERIFIED'
                    and proof['raw_sha256']['sdk_result'] == seed['sdk_sha256']
                    and [v['id'] for v in seed['baseline_resources']] ==
                        [seed['responses'][k]['id'] for k in ('uploaded', 'inline')]
                    and candidate['candidate_engine_sha256'] == package.sha(build/'q4t')
                    and candidate['ingress_sha256'] == package.sha(build/'q4t-ingress')
                    and candidate['reproduced_issued_engine'] == package.sha(predecessor.parent/'engine/q4t'),
                    'device, seed or predecessor identity differs')
    lifecycle.prepare_from_manifest(out, build, deployment, package.sha(predecessor),
                                    reuse.VECTOR_EXPIRATION_REVIEWED, KEY, SOURCES)
    store = out/'state/application-objects'
    approvals.seed(source, store, seed)
    for name in ('primary', 'light'):
        path = out/name/'plan.json'
        plan = package.read(path)
        command = plan['command']
        package.require(Path(command[command.index('--object-store-dir') + 1]) == store,
                        'capacity does not use the shared private video store')
        plan['limits'][KEY] = CALLS
        package.save(path, plan)


def verify(phase, plan, declared, current):
    proof = package.read(DEVICE)['candidate']
    seed = package.read(SEED)
    prior_file = phase/'previous-profile.json'
    prior = profile_record.read(prior_file)
    name = plan['name']
    change = plan[KEY]
    caps = prior['capabilities']
    expected = dict(caps, protocol_source_sha256=change['protocol'],
                    file_inputs=reuse.graphics_file_inputs(caps['file_inputs']))
    package.require(package.sha(prior_file) == change['previous'] == reuse.VECTOR_EXPIRATION_REVIEWED[name]
                    and plan['selected_sha256'] == change['release']
                    and change['protocol'] == proof['candidate_protocol']
                    and plan['binary_sha256'] == proof['candidate_engine_sha256']
                    and plan['ingress_sha256'] == proof['ingress_sha256']
                    and package.same_json(expected, declared)
                    and package.same_json(prior['capacity'], plan['capacity'])
                    and plan['limits'][KEY] == package.read(phase/'result.json')['counts'][KEY] == CALLS
                    and all(package.sha(p) == plan['sources'][str(p.relative_to(ROOT))] for p in SOURCES),
                    'changed video capacity, release, sources or capabilities')
    receipt = phase/RECEIPT
    check(package.read(receipt), seed, preceding(phase, name, seed))
    before = prior['business']['live']['evidence_sha256']
    package.require(reuse.VECTOR_EXPIRATION_RECEIPT in before, 'vector expiry predecessor missing')
    return {**{k: v for k, v in before.items() if k not in current}, RECEIPT: package.sha(receipt)}

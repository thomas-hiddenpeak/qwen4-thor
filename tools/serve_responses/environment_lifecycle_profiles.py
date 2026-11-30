"""Qualify the shared Agent workspace and pending tool call across the issued model profiles."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess

from tools.serve_live import profile_acceptance
from tools.serve_recovery import bundle, profile_live_reuse as reuse, profile_record
from tools.serve_responses.assistant_profiles import COMMON
from tools.serve_responses.beta_profile_acceptance import protocol
from tools.serve_service import package as pkg

ROOT = profile_acceptance.ROOT
PROOF = ROOT/'docs/evidence/serve-webhooks-20261124/environment-stream.json'
RELEASE = ROOT/'docs/evidence/serve-webhooks-20261124/delivery.json'
ACTOR = ROOT/'tools/serve_responses/environment_handoff_sdk.mjs'
RECEIPT = 'environment-handoff.json'
PREPARATION_PROOF = PROOF.with_name('pending-environment.json')
PREPARATION_RELEASE = RELEASE.with_name('environment-delivery.json')
PREPARATION_RECEIPT = 'preparation-handoff.json'


def prepare(out, build, deployment, preparation=False):
    release_path = PREPARATION_RELEASE if preparation else RELEASE
    proof_path = PREPARATION_PROOF if preparation else PROOF
    reviewed = reuse.HOSTED_LIFECYCLE_REVIEWED if preparation else reuse.WEBHOOK_REVIEWED
    key = 'preparation_handoff' if preparation else 'environment_handoff'
    proof = pkg.read(proof_path)
    if preparation:
        pkg.require(proof['status'] == 'ACCEPT_DURABLE_MULTI_FILE_PREPARATION_AND_SESSION_EVENTS'
                    and proof['official_payloads'] == 9 and proof['device']['fair']['runtime']['status'] == 'PASS',
                    'missing qualified workspace preparation')
    else:
        pkg.require(proof['status'] == 'ACCEPT_HOSTED_SESSION_SUSPEND_AND_RESUME_STREAM'
                    and proof['official_events'] == 4 and proof['device_runtime']['status'] == 'PASS',
                    'missing qualified workspace lifecycle')
    sources = (ACTOR, ACTOR.with_name('agent_webhook_turns.mjs'), Path(__file__), proof_path, release_path)
    prepare_candidate(out, build, deployment, release_path, reviewed, key, sources)


def prepare_candidate(out, build, deployment, release_path, reviewed, key, drivers):
    prepare_from_manifest(out, build, deployment, pkg.read(release_path)['publication']['primary'],
                          reviewed, key, drivers)


def prepare_from_manifest(out, build, deployment, manifest_sha256, reviewed, key, drivers,
                          *, live_workers=None, worker_directory=None):
    source = deployment/'build/service'
    manifest = bundle.verify(source, manifest_sha256)
    engine = pkg.verify(source/'engine', manifest['engine_manifest_sha256'])
    sources = pkg.read(build/'generated/q4t/server/chat_protocol_sources.json')
    pkg.require(all(pkg.sha(ROOT/name) == digest for name,digest in sources.items()),
                'workspace profiles require current source identity')
    candidate = dict(binary=pkg.sha(build/'q4t'), ingress=pkg.sha(build/'q4t-ingress'))
    protected = {str(deployment/'build'/n):pkg.sha(deployment/'build'/n)
                 for n in ('q4t','q4t.release.json','service/manifest.json',
                           'service.release.json','service-native-state/ledger.json')}
    pkg.require((live_workers is None) == (worker_directory is None),
                'qualified media workers and their directory must be supplied together')
    if live_workers is None:
        live_workers = dict(engine['live_workers'], engine_sha256=candidate['binary'])
        worker_directory = source/'engine'
    pkg.accepted_live_workers({'live_workers': live_workers}, candidate['binary'])
    profile_acceptance.prepare_profiles(out, manifest, engine, live_workers, candidate['ingress'],
        build=build, protected=protected, installed_workers=worker_directory,
        selected_manifest=source/'manifest.json',
        previous_fixture=deployment/'.q4t-work/serve-live-20261121/fixture-business-01')
    for name in profile_acceptance.PROFILES:
        phase = out/name
        plan = pkg.read(phase/'plan.json')
        previous = phase/'previous-profile.json'
        shutil.copyfile(source/('profile-'+name+'.json'), previous)
        anchor = pkg.sha(previous)
        pkg.require(anchor == reviewed[name] ==
                    manifest['recovery_profiles']['qualifications'][name]['evidence_sha256'],
                    'selected release capacity differs from the reviewed predecessor')
        ingress = phase/'engine/q4t-ingress'
        shutil.copy2(plan['ingress'], ingress)
        policy = pkg.read(phase/'client-policy.json')
        for client in policy['clients']:
            if client['id'] in ('alpha','beta'):
                client.update(max_output_tokens=512, requests_per_minute=250,
                              tokens_per_minute=32000, max_prompt_tokens=8192)
        pkg.save(phase/'client-policy.json', policy)
        shutil.copy2(phase/'client-policy.json',phase/'engine/client-policy.json')
        plan[key] = dict(previous=anchor, release=manifest_sha256, protocol=protocol(sources))
        plan.update(ingress=str(ingress),
                    client_policy_sha256=pkg.sha(phase/'client-policy.json'),
                    installed_policy_sha256=pkg.sha(phase/'engine/client-policy.json'))
        for path in drivers:
            plan['sources'][str(path.relative_to(ROOT))] = pkg.sha(path)
        pkg.save(phase/'plan.json',plan)


def business(stage, capabilities):
    plan = stage.plan
    primary = plan['name'] == 'primary'
    preparation = 'preparation_handoff' in plan
    receipt = PREPARATION_RECEIPT if preparation else RECEIPT
    release = PREPARATION_RELEASE if preparation else RELEASE
    params = dict(base=f"https://127.0.0.1:{plan['public_port']}/v1", key=stage.keys['alpha'],
                  other=stage.keys['beta'], sdk=plan['sdk_directory'],
                  phase='prepare' if primary else 'restore',
                  preparation=preparation, revision=pkg.read(release)['publication']['publication_revision'])
    if not primary:
        params['previous'] = pkg.read(stage.out.parent/'primary'/receipt)
    process = subprocess.run(['node',ACTOR],input=json.dumps(params),capture_output=True,
        text=True,timeout=160,env=dict(os.environ,NODE_EXTRA_CA_CERTS=plan['tls']['certificate']))
    (stage.out/'environment-handoff.stderr').write_text(process.stderr)
    pkg.require(process.returncode == 0, 'environment SDK handoff failed for '+plan['name'])
    pkg.save(stage.out/receipt,json.loads(process.stdout))
    verify(stage.out,plan,capabilities)


def verify(phase, plan, capabilities):
    preparation = 'preparation_handoff' in plan
    change = plan['preparation_handoff' if preparation else 'environment_handoff']
    receipt = PREPARATION_RECEIPT if preparation else RECEIPT
    release_path = PREPARATION_RELEASE if preparation else RELEASE
    reviewed = reuse.HOSTED_LIFECYCLE_REVIEWED if preparation else reuse.WEBHOOK_REVIEWED
    name = plan['name']
    prior = profile_record.read(phase/'previous-profile.json')
    expected = dict(prior['capabilities'], protocol_source_sha256=change['protocol'])
    if preparation:
        expected['hosted_environment_preparation'] = reuse.PREPARATION_CAPABILITY
    else:
        expected['hosted_environment_lifecycle'] = reuse.HOSTED_LIFECYCLE_CAPABILITY
    release = pkg.read(release_path)['publication']
    pkg.require(pkg.sha(phase/'previous-profile.json') == change['previous'] == reviewed[name]
                and plan['selected_sha256'] == change['release'] == release['primary']
                and pkg.same_json(expected,capabilities) and plan['capacity'] == prior['capacity'],
                'workspace declaration, capacity or released predecessor differs')
    row = pkg.read(phase/receipt)
    pkg.require(row['sdk'] == '7.47.0' and row['peer'] == 404 and row['bytes'] == release_path.stat().st_size
                and row['sha256'] == pkg.sha(release_path), 'release file or scope isolation differs')
    if preparation:
        original = row if name == 'primary' else row['previous']
        pkg.require(original['initial_state'] == 'pending' and
                    len(set(original['deleted_sources'])) == len(original['deleted_sources']) == 2 and
                    all(isinstance(key,str) and key.startswith('file_') for key in original['deleted_sources']),
                    'missing original pending prewarm and deleted source identities')
    if name == 'primary':
        ids = dict(environment='environment_', session='agent_session_', sibling='agent_session_',
                   turn='turn_', call='call_')
        pkg.require(row['phase'] == 'prepare' and row['session'] != row['sibling'] and
                    row['file'] == '/workspace/outputs/published.json' and all(
                    isinstance(row[k], str) and row[k].startswith(prefix) for k,prefix in ids.items()),
                    'primary did not preserve shared workspace and pending client call')
    else:
        import re
        old = pkg.read(phase.parent/'primary'/receipt)
        revision = release['publication_revision']
        pkg.require(row['phase'] == 'restore' and pkg.same_json(row['previous'],old)
                    and row['turns'] == [old['turn']] and row['call'] == old['call']
                    and re.search(rf'\b{revision}\b', row['answer']) and row['chat'] == '42'
                    and isinstance(row['artifact'],str) and row['artifact'],
                    'light did not finish the original tool call or recover its file')
    inherited = prior['business']['live']['evidence_sha256']
    pkg.require(COMMON <= inherited.keys() and ('environment-handoff.json' if preparation else 'webhook-handoff.json') in inherited,
                'missing issued profile evidence')
    return {**{k:v for k,v in inherited.items() if k not in COMMON},receipt:pkg.sha(phase/receipt)}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('output','build','deployment'):
        parser.add_argument('--'+key,type=Path,required=True)
    parser.add_argument('--preparation', action='store_true')
    args = parser.parse_args()
    out = args.output.resolve()
    pkg.require(out.is_relative_to(ROOT/'.q4t-work'),'private evidence directory required')
    prepare(out,args.build.resolve(strict=True),args.deployment.resolve(strict=True), args.preparation)

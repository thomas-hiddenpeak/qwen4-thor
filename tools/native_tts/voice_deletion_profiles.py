"""Qualify the scoped consent and voice DELETE wire types on both capacities."""
import hashlib
import os
from pathlib import Path
import re

from tools.serve_recovery import profile_live_reuse as history, profile_record
from tools.serve_service import package

ROOT = Path(__file__).resolve().parents[2]
KEY = 'voice_deletion'
RECEIPT = 'voice-deletion.json'
DIRECTORY = ROOT/'docs/evidence/serve-voice-deletion-contract-20261129'
PROOF = DIRECTORY/'device.json'
FIXTURE = DIRECTORY/'capacity-fixture/manifest.json'
# Only alpha owns these records. The blob contents are literal CPU test strings.
OWNER = hashlib.sha256(b'client:alpha').hexdigest()
FILENAME = re.compile(OWNER + r'\.(?:voice\.voice_|voice_consent\.cons_|tool_run\.tool_run_)[0-9a-f]{32}\.json')


def fixture():
    data = package.read(FIXTURE)
    package.require(data['format'] == 'q4t-test-voice-registry-v1' and
                    set(data['pairs']) == {'primary', 'light'} and len(data['files']) == 8,
                    'Wrong native test-store fixture')
    records = {}
    files = []
    for name, digest in data['files'].items():
        package.require(FILENAME.fullmatch(name), 'Invalid native fixture filename')
        path = FIXTURE.parent/name
        package.require(path.is_file() and not path.is_symlink() and
                        path.stat().st_size <= 65536 and package.sha(path) == digest,
                        'Native fixture contents differ')
        record = package.read(path)['record']
        package.require(name == f"{OWNER}.{record['kind']}.{record['id']}.json" and
                        record['owner'] == OWNER, 'Wrong native fixture owner or record')
        records[record['id']] = record
        files.append(path)
    pairs = list(data['pairs'].values())
    package.require(all(len(pair) == 2 and re.fullmatch(r'cons_[0-9a-f]{32}', pair[0])
                        and re.fullmatch(r'voice_[0-9a-f]{32}', pair[1]) for pair in pairs)
                    and len(set(pairs[0]+pairs[1])) == 4 and set(pairs[0]+pairs[1]) <= records.keys()
                    and all(records[vid]['data']['consent'] == cid for cid, vid in pairs),
                    'Missing or reused qualification pair')
    return data['pairs'], files


def install_store(store, files):
    store.mkdir(mode=0o700)
    entries = [('.q4t-format', b'q4t-native-object-store-v1\n')]
    entries.extend((source.name, source.read_bytes()) for source in files)
    for name, data in entries:
        fd = os.open(store/name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'wb') as dest:
            dest.write(data)


def prepare(out, build, deployment):
    from tools.serve_responses import environment_lifecycle_profiles as lifecycle

    proof = package.read(PROOF)
    selected = deployment/'build/service'
    pairs, files = fixture()
    release = package.sha(selected/'manifest.json')
    package.require(proof['status'] == 'PASS' and proof['predecessor_package'] == release and
                    proof['candidate_engine'] == package.sha(build/'q4t') and
                    proof['request_file_sha256'] == package.sha(DIRECTORY/'requests.json'),
                    'Candidate or selected voice-deletion evidence differs')
    lifecycle.prepare_from_manifest(out, build, deployment, release,
        history.VECTOR_INGESTION_REVIEWED, KEY, (Path(__file__), PROOF, FIXTURE, *files))
    install_store(out/'state/application-objects', files)
    for name, pair in pairs.items():
        path = out/name/'plan.json'
        plan = package.read(path)
        plan[KEY]['pair'] = pair
        plan['limits'][KEY] = 1
        package.save(path, plan)


def operations(pair):
    consent = '/v1/audio/voice_consents/'+pair[0]
    voice = '/v1/audio/voices/'+pair[1]
    return [('alpha','GET',consent,200), ('beta','DELETE',voice,404),
            ('alpha','DELETE',consent,200), ('alpha','DELETE',voice,200),
            ('alpha','DELETE',voice,404), ('alpha','GET',consent,404)]


def check(rows, pair):
    expected = operations(pair)
    package.require(len(rows) == len(expected), 'Incomplete voice deletion sequence')
    for i, (row, step) in enumerate(zip(rows, expected)):
        package.require((row['client'], row['method'], row['path'], row['status']) == step,
                        f'Wrong response to {step[0]} {step[1]} {step[2]}: HTTP {row.get("status")}')
        value = row['body']
        if step[-1] == 404:
            error = value.get('error')
            package.require(isinstance(error, dict) and isinstance(error.get('code'), str)
                            and error['code'] and 'id' not in value, 'Wrong absent voice response')
        elif i == 0:
            package.require(value.get('id') == pair[0] and value.get('object') == 'audio.voice_consent',
                            'Wrong owner consent read')
        else:
            id_, tag = (pair[0], 'audio.voice_consent') if i == 2 else (pair[1], 'audio.voice.deleted')
            package.require(package.same_json(value, dict(id=id_, object=tag, deleted=True)),
                            'Wrong voice deletion body')


def business(stage):
    stage.budget(KEY)
    pair = stage.plan[KEY]['pair']
    rows = []
    for client, method, path, _ in operations(pair):
        status, body = stage.api(method, path, client=client)
        rows.append(dict(client=client, method=method, path=path, status=status, body=body))
    package.save(stage.out/RECEIPT, rows)
    check(rows, pair)
    stage.same_model()


def verify(phase, plan, capabilities, current):
    proof = package.read(PROOF)
    prior = profile_record.read(phase/'previous-profile.json')
    old_hashes = prior['business']['live']['evidence_sha256']
    change, name = plan[KEY], plan['name']
    pairs, files = fixture()
    package.require(change['pair'] == pairs[name] and
                    package.sha(phase/'previous-profile.json') == change['previous'] == history.VECTOR_INGESTION_REVIEWED[name]
                    and plan['selected_sha256'] == change['release'] == proof['predecessor_package']
                    and plan['binary_sha256'] == proof['candidate_engine']
                    and package.same_json(capabilities, dict(prior['capabilities'], protocol_source_sha256=change['protocol']))
                    and history.VECTOR_INGESTION_RECEIPT in old_hashes
                    and all(plan['sources'][str(p.relative_to(ROOT))] == package.sha(p)
                            for p in (Path(__file__), PROOF, FIXTURE, *files)),
                    'Voice profile identity, fixture or reviewed predecessor differs')
    check(package.read(phase/RECEIPT), pairs[name])
    return {**{k:v for k,v in old_hashes.items() if k not in current}, RECEIPT:package.sha(phase/RECEIPT)}

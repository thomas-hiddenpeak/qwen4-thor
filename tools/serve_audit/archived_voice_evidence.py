"""Read the original rev326 SDK exchanges, including streamed speech and the unprompted ASR."""
import base64
from collections import Counter
from email import policy
from email.parser import BytesParser
import hashlib
import json
from pathlib import Path
import tarfile
from urllib.parse import parse_qsl, urlsplit

from tools.native_tts import voice_service_acceptance as voice

from .producer_sdk_evidence import require
from .render_sdk_matrix import CATALOG, sha

SDK = 'python-3.55.1'
CAMPAIGN = 'voice-sdk-rev326'
QUALIFICATION = 'serve-archived-voice-sdk-20261130/qualification.json'
ROOT = '.q4t-work/serve-custom-voices-20261118/voice-sdk-tls-'
CONSENTS = '/audio/voice_consents'
VOICES = '/audio/voices'
SPEECH = '/audio/speech'
CHAT = '/chat/completions'
# The reader's first Chat invocation failed before making an HTTP request.
CASES = (
    ('negated', 'consent', 'rename', 'consent-other', 'consent-list', 'quota',
     'consent-after-entry-restart', 'voice-other', 'voice-mismatch', 'voice', 'speech-other', 'speech'),
    ('retained-consent', 'chat', 'chat-history', 'revoke', 'revoked-speech', 'revoked-chat', 'delete-voice'),
)
FAILURES = {'negated': (400, 'voice_consent_mismatch'), 'quota': (429, 'client_tpm_exhausted'),
            'voice-mismatch': (400, 'voice_speaker_mismatch'),
            **{name: (404, 'object_not_found') for name in
               ('consent-other', 'voice-other', 'speech-other', 'revoked-speech', 'revoked-chat')}}
SUFFIXES = ('.request.json', '.sdk.json', '.wire', '.wire.request')


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def entries(directory, names, index_key):
    index = json.loads((directory / 'index.json').read_bytes())
    archive = directory / 'records.tar.gz'
    require(sha(archive) == index['archive_sha256'], 'Historical voice archive differs')
    selected = {}
    with tarfile.open(archive, 'r|gz') as stream:
        for entry in stream:
            if entry.name not in names:
                continue
            meta = index[index_key][entry.name]
            require(entry.name not in selected and entry.isfile() and
                    0 <= entry.size == meta['bytes'] <= 4 * 1024 * 1024, 'Unexpected voice archive member')
            data = stream.extractfile(entry).read()
            require(len(data) == entry.size and digest(data) == meta['sha256'], 'Voice member checksum differs')
            selected[entry.name] = data
    require(set(selected) == names, 'Missing voice evidence member')
    return selected, index['archive_sha256']


def recording(raw, mime):
    message = BytesParser(policy=policy.default).parsebytes(
        ('Content-Type: ' + mime + '\r\nMIME-Version: 1.0\r\n\r\n').encode('ascii') + raw)
    fields, audio = {}, []
    for part in message.iter_parts():
        name = part.get_param('name', header='content-disposition')
        value = part.get_payload(decode=True)
        if part.get_filename() is None:
            require(name not in fields, 'Repeated multipart field')
            fields[name] = value.decode('utf-8')
        else:
            require(part.get_content_type() == 'audio/wav', 'Unexpected recording media type')
            audio.append((name, value))
    item, = audio
    return fields, item


def register(evidence):
    managed = evidence / 'serve-voice-managed-recovery-20261119'
    folder = 'service-package-01/bundle/'
    manifest, engine = folder + 'manifest.json', folder + 'engine/manifest.json'
    members, archive_hash = entries(managed, {manifest, engine}, 'records')
    recovery = json.loads((managed / 'acceptance.json').read_bytes())
    path = evidence / 'serve-voice-delivery-20261119/acceptance.json'
    release = json.loads(path.read_bytes())
    package = release['current']
    bundle = json.loads(members[manifest])
    require(release['status'] == 'ACCEPT_NATIVE_REGISTERED_VOICE_DELIVERY' and release['state'] == 'STOPPED'
            and recovery['status'] == 'ACCEPT_NATIVE_REGISTERED_VOICE_SERVICE_COMPOSITION',
            'Registered voice release incomplete')
    require(release['revision'] == 326 and package['manifest_sha256'] == digest(members[manifest])
            == recovery['candidate']['manifest_sha256'] and
            bundle['engine_manifest_sha256'] == digest(members[engine]) and
            json.loads(members[engine])['files']['q4t'] == package['engine_binary_sha256']
            == recovery['binary_sha256'], 'Historical engine or registered service differs')
    return dict(revision=release['revision'], manifest=package['manifest_sha256'],
                engine=package['engine_binary_sha256'], ingress=bundle['files']['bin/q4t-ingress'],
                package_archive_sha256=archive_hash, delivery=str(path.relative_to(evidence)),
                delivery_sha256=sha(path))


def run_members():
    names = set()
    for stage, (cases, label) in enumerate(zip(CASES, ('speech-asr', 'chat-asr'), strict=True), 1):
        prefix = f'{ROOT}{stage:02d}/'
        names.update(prefix+n for n in ('plan.json', 'lease/exit.json', 'lease/nvml-queries.jsonl',
                                        'run/result.json', 'run/cleanup.json'))
        names.update(prefix+'run/'+case+suffix for case in cases for suffix in SUFFIXES)
        names.update(prefix+'run/'+label+suffix for suffix in ('.request.json', '.request.body', '.wire', '.quality.json'))
    names.add(ROOT+'01/run/chat.sdk.json')
    return names


def asr_check(files, prefix, wave, expected):
    request = json.loads(files[prefix+'.request.json'])
    data = files[prefix+'.request.body']
    fields, (part, actual) = recording(data, request['content_type'])
    require((request['method'], request['path'], request['client']) == ('POST', '/v1/audio/transcriptions', 'audio') and
            request['body_sha256'] == digest(data) and request['body_bytes'] == len(data) and
            set(fields) == {'model', 'response_format'} and part == 'file' and actual == wave,
            'Unprompted ASR did not receive the original generated audio')
    value = json.loads(files[prefix+'.wire'])
    quality = json.loads(files[prefix+'.quality.json'])
    require(quality['response'] == value and quality['expected'] == expected and value['usage']['input_token_details']['audio_tokens'] > 0,
            'Retained recognition result or audio usage differs')
    voice.check_transcript(value, expected)
    return dict(sha256=digest(wave), bytes=len(wave), transcript=value['text'])


def read_exchange(files, prefix, name, port):
    root = prefix + 'run/' + name
    request, client = (json.loads(files[root+k]) for k in ('.request.json', '.sdk.json'))
    raw_request, raw_reply = (files[root+k] for k in ('.wire.request', '.wire'))
    wire, = client['exchanges']
    code = FAILURES.get(name)
    status = code[0] if code else 200
    require(client['version'] == '3.55.1' and client['ok'] is (code is None) and wire['status'] == status and
            (len(raw_request), digest(raw_request)) == (wire['request_bytes'], wire['request_sha256']) and
            (len(raw_reply), digest(raw_reply)) == (client['wire_bytes'], client['wire_sha256']),
            'Archived SDK request, response bytes, version or status differs')
    url = urlsplit(wire['url'])
    require((url.scheme, url.netloc) == ('https', f'127.0.0.1:{port}') and url.path.startswith('/voice-test/v1/'),
            'SDK exchange used another native TLS endpoint')
    headers = wire['response_headers']
    trace = headers['x-request-id']
    require(isinstance(trace, str) and trace.startswith('req-'), 'Missing archived HTTP request ID')
    mime = headers['content-type'].split(';')[0]
    row = dict(method=wire['method'], path=url.path.removeprefix('/voice-test'), query=url.query,
               trace=trace, status=status, mime=mime, request_sha256=digest(raw_request), reply_sha256=digest(raw_reply))
    fields = request['request']
    if request['clip'] is not None:
        form, (field, audio) = recording(raw_request, wire['content_type'])
        require(form == fields and field == ('recording' if request['action'] == 'consent_create' else 'audio_sample')
                and digest(audio) == request['clip']['sha256'], 'Original consent or voice upload differs')
    elif raw_request:
        body = json.loads(raw_request)
        expected = ({'name': fields['name']} if request['action'] == 'consent_update' else fields)
        require(body == expected, 'SDK JSON differs from the voice request')
    if code:
        voice.checked_error(status, raw_reply, *code)
        require(client['error']['status'] == status, 'Missing SDK error for the original rejected request')
    elif mime == 'application/json':
        require(json.loads(raw_reply) == client['result'], 'SDK JSON result differs from HTTP bytes')
    return row, request, client, raw_reply


def schema_result(name, row, raw, catalog, contract):
    method, route = catalog.match(row, client=SDK)
    if row['mime'] == 'text/event-stream':
        require(name in ('chat', 'speech'), 'Unexpected voice stream')
        result = 'stream'
    else:
        require(row['mime'] == 'application/json', 'Unexpected voice response type')
        error = f"{method} {route} HTTP {row['status']}, request {row['trace']}: object failed enum"
        result = ('rejected_object_enum' if name == 'delete-voice' else
                  'common_error' if name in ('quota', 'speech-other', 'revoked-speech') else 'operation')
        if contract is not None:
            try:
                _, _, observed = contract.check(row, json.loads(raw), client=SDK)
            except ValueError as exc:
                if name != 'delete-voice' or str(exc) != error:
                    raise
                observed = 'rejected_object_enum'
            require(observed == result, 'Original response schema classification changed')
    return dict(case=name, method=method, route=route, status=row['status'], trace=row['trace'],
                request_sha256=row['request_sha256'], reply_sha256=row['reply_sha256'], check=result)


def collect(evidence, catalog, contract=None):
    receipt = evidence / 'serve-voice-sdk-tls-20261119'
    files, archive_hash = entries(receipt, run_members(), 'files')
    source = register(evidence)
    report = json.loads((receipt / 'result.json').read_bytes())
    require(report['status'] == 'PASS_OFFICIAL_PYTHON_SDK_VOICE_NATIVE_TLS_SCOPED_LIFECYCLE'
            and report['engine_sha256'] == source['engine'] and report['sdk_version'] == '3.55.1'
            and report['source_and_defaults_unchanged'] and report['original_client_failure_preserved'],
            'Voice SDK acceptance or executable differs')
    read = lambda path: json.loads(files[path])
    captures, stages = {}, []
    local = read(ROOT+'01/run/chat.sdk.json')
    require(not local['ok'] and not local['exchanges'] and local['error']['type'] == 'TypeError',
            'Initial client-side failure acquired a spurious HTTP exchange')
    for number, cases in enumerate(CASES, 1):
        prefix = f'{ROOT}{number:02d}/'
        plan, lease, result, cleanup = (read(prefix+p) for p in
                ('plan.json','lease/exit.json','run/result.json','run/cleanup.json'))
        status, code = ('COMMAND_FAILED', 1) if number == 1 else ('COMPLETED', 0)
        observed = report['leases'][f'voice-sdk-tls-{number:02d}']
        samples = [json.loads(line) for line in files[prefix+'lease/nvml-queries.jsonl'].splitlines()]
        require(plan['http']['binaries']['engine']['sha256'] == source['engine'] and
                plan['ingress']['sha256'] == source['ingress'] and plan['sdk']['version'] == '3.55.1' and
                (lease['status'], lease['child_returncode'], lease['compute_backend'], lease['lease_inherited_by_child']) ==
                (status, code, 'nvml', True) and observed['status'] == status and
                observed['all_nvml_ok'] and observed['owned_cleanup'] and
                len(samples) == observed['nvml_queries'] > 0 and
                all((r['status'], r['returncode']) == ('OK', 0) for r in samples) and
                result['counts']['starts'] == 1 and cleanup['remaining'] == [] and
                cleanup['model_exit'] == 0 and cleanup['ports_released'] and cleanup['lease_continuously_held'],
                'Original SDK host, model, monitoring or cleanup differs')
        for name in cases:
            captures[name] = read_exchange(files, prefix, name, plan['edge_port'])
        stages.append(dict(status=status, requests=len(cases), samples=len(samples), seconds=result['seconds']))
    consent = voice.checked_metadata(200, captures['consent'][3], 'voice_consent')
    renamed = voice.checked_metadata(200, captures['rename'][3], 'voice_consent')
    sample = voice.checked_metadata(200, captures['voice'][3], 'voice')
    cid, vid = consent['id'], sample['id']
    require(renamed == dict(consent, name='local-consent-renamed') and
            all(json.loads(captures[n][3]) == renamed for n in ('retained-consent','consent-after-entry-restart')) and
            json.loads(captures['consent-list'][3]) == dict(object='list', data=[renamed], first_id=cid, last_id=cid, has_more=False)
            and json.loads(captures['revoke'][3]) == dict(id=cid, deleted=True, object='audio.voice_consent'),
            'Consent rename, page, restored read or revocation differs')
    request = captures['speech'][1]['request']
    require(request['voice'] == {'id': vid} and request == captures['revoked-speech'][1]['request'] and
            request == captures['speech-other'][1]['request'] and request['response_format'] == 'wav'
            and request['stream_format'] == 'sse', 'Speech did not use the registered voice')
    speech = captures['speech'][3]
    require(captures['speech'][2]['result'] == dict(bytes=len(speech), sha256=digest(speech)), 'SDK Speech stream differs')
    generated, _ = voice.speech.sse(speech)
    voice.check_wave(generated)
    speech_result = asr_check(files, ROOT+'01/run/speech-asr', generated, request['input'])
    states, usage, events = voice.chat.parse_stream(captures['chat'][3], 1)
    voice.chat.check_usage(usage, 1)
    require(events == captures['chat'][2]['result']['events']
            and captures['chat'][1]['request']['audio']['voice'] == {'id': vid}, 'Original Chat stream or voice differs')
    chat_audio = base64.b64decode(states[0]['data'], validate=True)
    voice.check_wave(chat_audio)
    chat_result = asr_check(files, ROOT+'02/run/chat-asr', chat_audio, voice.TARGETS[1])
    history = json.loads(captures['chat-history'][3])
    require(history['id'] == events[0]['id'] and history['choices'][0]['message']['audio']['id'] == states[0]['id'],
            'Stored audio message differs from its stream')
    actions = {
        'consent_create': ('POST', CONSENTS), 'consent_list': ('GET', CONSENTS),
        'consent_update': ('POST', CONSENTS+'/'+cid), 'consent_retrieve': ('GET', CONSENTS+'/'+cid),
        'consent_delete': ('DELETE', CONSENTS+'/'+cid), 'voice_create': ('POST', VOICES),
        'voice_delete': ('DELETE', VOICES+'/'+vid), 'speech': ('POST', SPEECH),
        'chat': ('POST', CHAT), 'chat_retrieve': ('GET', CHAT+'/'+history['id']),
    }
    packets, checks, seen = [], [], set()
    for name, (row, request, _, raw) in captures.items():
        verb, path = actions[request['action']]
        expected_role = 'tiny' if name == 'quota' else 'other' if name.endswith('-other') else 'audio'
        require(row['trace'] not in seen and request['client'] == expected_role and
                (row['method'],row['path']) == (verb, '/v1'+path) and
                parse_qsl(row['query']) == ([('limit','1')] if name == 'consent-list' else []),
                'Voice HTTP request, tenant or cursor differs')
        seen.add(row['trace'])
        checks.append(schema_result(name, row, raw, catalog, contract))
        if request['action'] == 'voice_create':
            require(request['request']['consent'] == cid, 'Voice sample is bound to another consent')
        if name == 'delete-voice':
            # The actual HTTP 200 had the older, invalid object enum. Preserve it separately.
            require(json.loads(raw) == dict(id=vid, deleted=True, object='audio.voice'), 'Historical deletion changed')
            continue
        packets.append((SDK,row))
    require(len(seen) == 19 and len(packets) == 18, 'Original voice SDK request count differs')
    counts = Counter(str(r['status']) for _,r in packets)
    metadata = dict(source, sdk=SDK, requests=len(packets), transport='authenticated native TLS with private path prefix',
                    observed='candidate requests matched to subsequently issued rev326 engine and ingress',
                    receipt=receipt.name+'/result.json', receipt_sha256=sha(receipt/'result.json'),
                    wire=receipt.name+'/records.tar.gz', wire_sha256=archive_hash, stages=stages,
                    unindexed_schema_failure=captures['delete-voice'][0], local_failures_without_http=1,
                    speech_content=speech_result, chat_content=chat_result)
    proof = dict(sdk=SDK, registered=source, archive_sha256=archive_hash,
                 official_openapi_sha256=json.loads(CATALOG.read_bytes())['official_openapi_sha256'],
                 original_http=len(captures), indexed_http=len(packets), indexed_status=dict(counts),
                 schema_counts=dict(Counter(r['check'] for r in checks)), checks=checks,
                 generated_speech=speech_result, generated_chat_audio=chat_result,
                 non_sdk_asr_controls=2, local_failures_without_http=1, listening=report['listening'])
    return packets, counts, metadata, proof


def archived_voice_campaign(evidence, catalog):
    packets, counts, metadata, proof = collect(evidence, catalog)
    path = evidence / QUALIFICATION
    require(json.loads(path.read_bytes()) == proof, 'Voice qualification and original SDK bytes differ')
    return CAMPAIGN, packets, counts, dict(metadata, qualification=QUALIFICATION, qualification_sha256=sha(path))


if __name__ == '__main__':
    import argparse
    from .json_response_contract import JsonResponseContract
    from .sdk_business_evidence import Catalog, EVIDENCE

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--openapi', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    require(sha(args.openapi) == json.loads(CATALOG.read_bytes())['official_openapi_sha256'],
            'OpenAPI file differs from the SDK catalog')
    catalog = Catalog.published()
    contract = JsonResponseContract(json.loads(args.openapi.read_bytes()), catalog)
    *_, qualification = collect(EVIDENCE, catalog, contract)
    args.output.write_text(json.dumps(qualification, indent=2, ensure_ascii=False) + '\n')

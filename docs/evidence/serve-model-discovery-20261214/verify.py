"""Check the two TLS histories and reproduce the previous source upgrade offline."""
import gzip
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile

from jsonschema import Draft202012Validator

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.project_tasks import budget, engine, migration, migration_fixtures, protocol, store
from tools.project_tasks.live_worker import QUESTION

MODEL = 'qwen3.8-flash-next'
ALIAS = '项目/voice'
ISSUED = HERE.parent / 'serve-observer-mov-release-20261213'


def read(path):
    return json.loads(path.read_bytes())


def sha(data):
    return hashlib.sha256(data).hexdigest()


def sources_and_devices():
    build = read(HERE / 'native-build.json')
    record = read(HERE / 'device.json')
    lease = read(HERE / 'lease.json')
    assert lease['child_returncode'] == 0 and lease['status'] == 'COMPLETED'
    assert lease['nvml_session']['worker_reaped'] and lease['nvml_session']['status'] == 'OK'
    timing = read(HERE / 'timing.json')
    assert timing['start']['event'] == 'lease_acquired' and timing['end']['event'] == 'lease_released'
    assert timing['seconds'] == round(timing['end']['monotonic'] - timing['start']['monotonic'], 2)
    assert record['status'] == 'PASS' and record['protected_unchanged'] and record['ports_free']
    pub = read(ISSUED / 'issued.json')['publication']
    pairs = read(ISSUED / 'registration/packages.json')
    assert record['protected_files'] == pub['protected_files'] == 13
    assert record['registered'] == pub['publication_revision'] == 780
    assert record['ingress'] == pairs['primary']['ingress_sha256']
    old, new = record['servers']
    assert old['binary'] == build['registered_engine'] == pub['engine']
    assert new['binary'] == build['candidate'] and new['protocol'] == build['protocol']
    assert all(v['ready_after_tasks'] and v['exit'] == 0 for v in (old, new))
    for role, row in read(HERE / 'installed.json').items():
        package = pairs[role]
        assert row['manifest'] == pub[role] == package['manifest_sha256']
        assert row['engine_manifest'] == package['engine_manifest_sha256']
        assert row['protocol'] == package['protocol'] and row['profile'] == 'qwen3.8-openai-v4'
        assert all(package['client_files'][k] == v for k,v in row['chat_readers'].items())
        assert row['node'] == ['incompatible message profile', MODEL, 'capability model mismatch']
        assert row['python'] == [MODEL, 'capability model mismatch']
    assert pairs['primary']['protocol'] == old['protocol']
    with tarfile.open(HERE / 'records.tar.gz', 'r:gz') as archive:
        source = json.load(archive.extractfile('previous.json'))
        target = json.load(archive.extractfile('candidate.json'))
    assert source.keys() == target.keys() and len(source) == build['native_inputs'] == 1152
    for manifest, identity in ((source, old), (target, new)):
        raw = ''.join(f'{k}:{manifest[k]}\n' for k in sorted(manifest)).encode()
        assert sha(raw) == identity['protocol']
    assert {k: [source[k], v] for k,v in target.items() if source[k] != v} == build['changed_inputs']
    assert all(sha((ROOT/k).read_bytes()) == target[k] for k in build['changed_inputs'])
    first = (HERE / 'native-first.txt').read_text().splitlines()
    correction = (HERE / 'native-correction.txt').read_text().splitlines()
    failed = [s[7:] for s in first if s.startswith('[FAIL] ')]
    assert failed == ['chat_capabilities_native_video_separates_model_and_codec_readiness']
    assert correction[0] == '[PASS] ' + failed[0]
    assert len({s for s in first + correction if s.startswith('[PASS] ')}) == build['tests'] == 30
    return old['protocol'], new['protocol']


def discovery(wire, previous, current):
    old, new, catalog = (json.loads(wire[k]) for k in ('previous', 'candidate', 'catalog'))
    assert old['template'] == new['template']
    assert old['template']['message_profile'] == 'qwen3.8-openai-v4'
    assert old['model'] == new['model'] == MODEL and 'model_aliases' not in old
    aliases = new['model_aliases']
    assert len(aliases) == 32 and set(aliases) >= {ALIAS, 'project/voice'}
    assert [v['id'] for v in catalog['data']] == [MODEL, *aliases, 'qwen3-asr-0.6b']
    assert len(wire['candidate'].encode()) > 65536
    for name, model, digest in [('previous', MODEL, previous), ('candidate', ALIAS, current)]:
        result = engine.chat.read_capabilities(io.BytesIO(wire[name].encode()), model, protocol_sha256=digest)
        assert result['model'] == MODEL
    for caps, name in [(old, ALIAS), (new, 'qwen3-asr-0.6b'), (new, 'unknown')]:
        try:
            engine.chat.validate_capabilities(caps, name)
        except engine.chat.ProtocolError:
            continue
        raise AssertionError('unknown alias accepted')
    for spec in ('serve-openapi-v1.json', 'serve-openapi-bundle-v1.json'):
        paths = read(ROOT / 'docs' / spec)['paths']
        def validator(route):
            schema = paths[route]['get']['responses']['200']['content']['application/json']['schema']
            Draft202012Validator.check_schema(schema)
            return Draft202012Validator(schema)
        caps = validator('/v1/capabilities')
        caps.validate(old)
        caps.validate(new)
        invalid = [None, 'alias', [''], ['a b'], ['a', 'a'], ['a' * 257], aliases + ['one_more']]
        assert all(not caps.is_valid(dict(new, model_aliases=bad)) for bad in invalid)
        models = validator('/v1/models')
        models.validate(catalog)
        extra = [dict(catalog['data'][0], id=f'aux-{i}') for i in range(5)]
        assert models.is_valid(dict(catalog, data=catalog['data'] + extra[:4]))
        assert not models.is_valid(dict(catalog, data=catalog['data'] + extra))
    return new['template']['reference_sha256']


def task_wire(label, task, expected, template):
    stored = read(HERE / 'tasks.json')[label]
    first, second = task['exchanges']
    final = task['final']
    assert final['state'] == 'COMPLETED' and final['outcome'] == 'ANSWERED'
    assert final['runs'] == final['preflight_checks'] == final['requests'] == 2
    assert final['tool_attempts'] == final['saved_tool_results'] == 1
    assert final['read_repetitions'] == final['remaining_requests'] == final['remaining_tools'] == 0
    assert final.get('migrations', 0) == int(label == 'migration')
    before = task['before']
    assert before['writer_exit'] == -9 and before['prefix'] == stored['saved_revision']
    events = stored['event_sequence']
    assert events.count('tool_started') == events.count('tool_result') == 1
    assert events.index('tool_result') < events.index('run', 1) < len(events) - 1
    assert events[-1] == 'final' and stored['reader_source'] == store.digest(engine.sources())
    assert stored['served_model'] == MODEL
    obs = (HERE / (label + '-read.jsonl')).read_bytes()
    assert sha(obs) == before['reads'] and len(obs.splitlines()) == 1
    observed = json.loads(obs)
    assert observed['result']['source']['sha256'] == sha((ROOT / 'docs/MODEL.md').read_bytes())
    if label == 'migration':
        assert stored['previous_state'] == 'TOOLS_PENDING' and all(
            count == 1 for count in stored['original_counters'].values())
        releases = read(ROOT / migration.REGISTRY)['releases']
        original, = (r for r in releases if r['release'] == stored['source_release'])
        assert before['source'] == store.digest(original['runtime_sources'])
        bindings = [dict(model=MODEL, template_sha256=template, protocol_sha256=d) for d in expected]
        review = protocol.reviewed(*bindings)
        assert review == stored['protocol_review'] and review['archive_sha256'] == sha((ROOT / review['evidence']).read_bytes())
        try:
            protocol.reviewed(*reversed(bindings))
        except store.ContractError as error:
            assert error.code == 'protocol_unsupported'
        else:
            raise AssertionError('unreviewed reverse migration accepted')
    else:
        assert before['source'] == stored['reader_source']
    model = MODEL if label == 'migration' else ALIAS
    assert task['model'] == model
    for index, row in enumerate((first, second)):
        request, plan = row['request'], json.loads(row['plan'])
        assert request['tools'] == engine.TOOLS and request['max_tokens'] == 256
        assert request['tool_choice'] == ('required', 'none')[index]
        assert request['messages'][1] == dict(role='user', content=QUESTION)
        budget.validate(plan, request, dict(model=model, protocol_sha256=expected[index]), served_model=MODEL)
        reply = engine.chat.read_sse(io.BytesIO(row['stream'].encode()))
        assert reply.model == request['model'] == model and reply.id == request['request_id']
        assert reply.usage['prompt_tokens'] == plan['prompt_tokens'] == (700, 943)[index]
        if index == 0:
            invocation, = engine.chat.prepare_tool_calls(reply, engine.VALIDATORS)
            assert invocation.name == 'read_project_record' and invocation.arguments == dict(
                path='docs/MODEL.md', start_line=1, line_count=24)
            assert invocation.call_id == observed['invocation']['call_id']
            msg = second['request']['messages'][-1]
            assert msg['tool_call_id'] == invocation.call_id
            assert json.loads(msg['content'])['source'] == observed['result']['source']
        else:
            assert reply.finish_reason == 'stop' and reply.message['content'] == final['answer']
            assert 'Qwen4ExpForConditionalGeneration' in final['answer']
            assert '[docs/MODEL.md:L1-L24]' in final['answer']


def source_upgrade():
    driver = HERE.parent / 'serve-task-source-upgrade-20261214/verify.py'
    spec = importlib.util.spec_from_file_location('task_writer_tests', driver)
    helpers = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helpers)
    releases = read(ROOT / migration.REGISTRY)['releases']
    index, = (i for i, item in enumerate(releases) if item['evidence'] == str(
        (HERE / 'source-history.tar.gz').relative_to(ROOT)))
    build = ROOT / 'build'
    build.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=build) as directory:
        source = Path(directory) / 'historical'
        migration_fixtures.extract_runtime(index, source)
        old = json.loads(subprocess.check_output([sys.executable, '-IB', driver, '--old-writer', source]))
        assert old['runtime'] == releases[index]['runtime_sources']
        return dict(commit=releases[index]['source_commit'], **helpers.verify_anchor(source, old))


if __name__ == '__main__':
    previous, current = sources_and_devices()
    wire = json.loads(gzip.decompress((HERE / 'wire.json.gz').read_bytes()))
    template = discovery(wire, previous, current)
    task_wire('migration', wire['migration'], (previous, current), template)
    task_wire('alias', wire['alias'], (current, current), template)
    results = read(HERE / 'sdks.json')
    assert {r['sdk'] for r in results} == {'python-2.8.1', 'python-2.33.0', 'python-3.42.1',
        'python-3.55.1', 'node-6.34.0', 'node-7.47.0'}
    for sdk in results:
        assert sdk['routes'] == ['capabilities'] * 2 + ['models'] + ['chat/preflight', 'chat/completions'] * 4
        assert sdk['models'] == 34
    report = source_upgrade()
    if sys.argv[1:] == ['--write-upgrade']:
        (HERE / 'upgrade.json').write_text(json.dumps(report, indent=2, ensure_ascii=False) + '\n')
    assert report == read(HERE / 'upgrade.json')
    print('PASS: v4 discovery, 32 Chat aliases, distinct ASR, two TLS task histories, six SDKs and source migration')

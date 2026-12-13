"""Replay the seven device requests and the explicit upgrade from their parent main."""
import argparse
import base64
from copy import deepcopy
import gzip
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / 'tools/examples')]
import chat_client
from tools.project_tasks import migration, migration_fixtures, store


def load(path):
    return json.loads(path.read_bytes())


def sha(data):
    return hashlib.sha256(data).hexdigest()


def wire():
    rows = json.loads(gzip.decompress((HERE / 'http.json.gz').read_bytes()))
    assert set(rows) == {'invalid-ttl', 'preflight', 'write', 'read', 'no-marker', 'tool', 'tool-answer'}
    result = load(HERE / 'device-result.json')
    capture = load(HERE / 'tool-recapture.json')
    extra = json.loads(gzip.decompress((HERE / 'tool-recapture.http.json.gz').read_bytes()))
    assert set(extra) == {'tool', 'tool-answer'} and capture['posted'] == 2 and capture['starts'] == 1
    assert capture['status'] == 'PASS' and capture['model_exit'] == 0 and capture['registered_ledger_unchanged']
    assert capture['candidate'] == result['candidate'] and capture['protocol'] == result['protocol']
    assert rows['tool']['capture_error'] and rows['tool']['request'] == rows['tool-answer']['request']
    for label, reader in [('tool', chat_client.read_json), ('tool-answer', chat_client.read_sse)]:
        original = reader(io.BytesIO(rows[label]['response'].encode()))
        assert result['cases'][label]['message'] == original.message
        assert result['cases'][label]['id'] == original.id
    rows.update(extra)
    for name in ('gpu-lease.json', 'tool-recapture.lease.json'):
        lease = load(HERE / name)
        assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0
        assert lease['nvml_session']['worker_reaped'] and lease['nvml_session']['completed_queries'] > 0
    build = load(HERE / 'native-build.json')
    assert result['posted'] == 7 and result['starts'] == 1 and result['model_exit'] == 0
    assert result['status'] == 'PASS' and result['registered_ledger_unchanged']
    assert build['candidate'] == result['candidate'] and build['protocol'] == result['protocol']
    assert build['native_inputs'] == 1152 and build['prior_protocol'] != build['protocol']
    policy = 'src/server/prompt_cache_policy.cpp'
    assert set(build['changed_inputs']) == {policy}
    assert sha((ROOT / policy).read_bytes()) == build['changed_inputs'][policy][1]
    wav = ROOT / 'tests/fixtures/asr/asr_zh.wav'
    data = wav.read_bytes()
    assert sha(data) == result['audio_sha256']
    assert sha((ROOT / 'docs/MODEL.md').read_bytes()) == result['document_sha256']
    answers = {}
    for name, row in rows.items():
        assert row['http'] == (400 if name == 'invalid-ttl' else 200)
        is_preflight = name in ('invalid-ttl', 'preflight')
        assert row['path'] == ('/v1/chat/preflight' if is_preflight else '/v1/chat/completions')
        body = row['request']['request'] if is_preflight else row['request']
        parts = body['messages'][0]['content']
        assert parts[1]['type'] == 'input_audio' and parts[1]['input_audio']['format'] == 'wav'
        assert parts[1]['input_audio']['data'] == {'repo_file': str(wav.relative_to(ROOT)), 'sha256': sha(data)}
        parts[1]['input_audio']['data'] = base64.b64encode(data).decode()
        assert sha(json.dumps(row['request'], ensure_ascii=False, separators=(',', ':')).encode()) == row['request_sha256']
        assert parts[1].get('prompt_cache_breakpoint') == (None if name == 'no-marker' else
            {'mode': 'explicit', 'ttl': '1h' if name == 'invalid-ttl' else '12h'})
        if is_preflight:
            pre = json.loads(row['response'])
            if name == 'preflight':
                assert pre['status'] == 'requires_audio_preparation' and pre['input']['tokens'] is None
                assert pre['checks']['gpu_executed'] is False
            else:
                assert pre['error']['param'].endswith('messages[0].content[1].prompt_cache_breakpoint.ttl')
            continue
        raw = row['response'].encode()
        answer = (chat_client.read_sse if body.get('stream') else chat_client.read_json)(io.BytesIO(raw))
        record = capture if name in extra else result
        assert record['cases'][name] == dict(id=answer.id, finish=answer.finish_reason,
                                              usage=answer.usage, message=answer.message)
        detail, asr = answer.usage['prompt_tokens_details'], answer.usage['q4t_audio_preparation']
        assert detail['audio_tokens'] == asr['audio_tokens'] > 0 and asr['output_tokens'] > 0
        answers[name] = answer
    a, b, c = (answers[k] for k in ('write', 'read', 'no-marker'))
    assert all(x.message['content'].strip() == '交易' and x.finish_reason == 'stop' for x in (a,b,c))
    ticks = [x.usage['prompt_tokens_details']['cached_tokens'] for x in (a,b,c)]
    assert ticks[0] == ticks[2] == 0 and ticks[1] >= 1024
    logs = (HERE / 'cache-events.txt').read_text()
    writes = re.findall(r'\[prefix-cache\] request=' + re.escape(a.id) +
                        r' event=write prefix=(\d+) ttl=(\d+) saved=(\d+) bytes=(\d+)', logs)
    reads = re.findall(r'\[session-cache\] request=' + re.escape(b.id) +
                       r' event=restore prefix=(\d+) ms=\S+ error=(\S+) source=(\w+) layout=(\w+)', logs)
    assert [list(x) for x in writes] == result['writes'] and len(writes) == 1
    assert tuple(map(int,writes[0][:3])) == (ticks[1],43200,1) and int(writes[0][3]) > 0
    assert [list(x) for x in reads] == result['reads'] == [[str(ticks[1]), 'none', 'shared', 'mtp']]
    assert not re.search(r'\[prefix-cache\] request=' + re.escape(c.id) + ' event=write', logs)
    call = answers['tool']
    requested, = chat_client.prepare_tool_calls(call, {'read_release': lambda values: None if values == {} else False})
    issued = load(ROOT / 'docs/evidence/serve-observer-mov-release-20261213/issued.json')['publication']
    revision = issued['publication_revision']
    assert issued['engine'] == build['registered_engine'] and revision == result['revision']
    next_body = rows['tool-answer']['request']
    assert next_body['messages'] == chat_client.append_tool_results(rows['tool']['request']['messages'], call,
        {requested.call_id: json.dumps(dict(release=revision))})
    assert answers['tool-answer'].message['content'].strip() == str(revision)
    # Expanded optional response field; the original response omitted it.
    original = json.loads(rows['write']['response'])
    assert 'tool_calls' not in original['choices'][0]['message']
    variant = deepcopy(original)
    variant['choices'][0]['message']['tool_calls'] = None
    parsed = chat_client.read_json(io.BytesIO(json.dumps(variant).encode()))
    assert parsed.message['tool_calls'] is None and chat_client.append_final([], parsed) == [a.message]
    sdks = load(HERE / 'sdk.json')
    assert {r['sdk'] for r in sdks} == {'python-2.8.1', 'python-2.33.0', 'python-3.42.1',
                                         'python-3.55.1', 'node-6.34.0', 'node-7.47.0'}
    assert all(r['source'] == a.id and r['exposed_null'] and r['next_omits'] and
               r['content'] == '交易' for r in sdks)
    schema = load(HERE / 'official-contract.json')
    fields = schema['fields']
    request = fields['ChatCompletionRequestAssistantMessage']['tool_calls']
    assert fields['ChatCompletionResponseMessage']['tool_calls'] == {'anyOf': [request, {'type': 'null'}]}
    assert schema['tool_calls_type'] == 'array'
    assert fields['ChatCompletionRequestMessageContentPartAudio']['prompt_cache_breakpoint']['$ref'].endswith(
        '/PromptCacheBreakpointParam')
    assert schema['breakpoint']['properties']['ttl']['enum'] == ['30m','12h']
    part = load(ROOT / 'docs/serve-chat-request-v1.schema.json')['$defs']['audioPart']
    local = part['properties']['prompt_cache_breakpoint']
    assert local['required'] == ['mode'] and local['properties']['mode']['const'] == 'explicit'
    assert local['properties']['ttl']['enum'] == schema['breakpoint']['properties']['ttl']['enum']


def upgrade():
    parent = HERE.parent / 'serve-task-source-upgrade-20261214/verify.py'
    module_spec = importlib.util.spec_from_file_location('project_task_upgrade', parent)
    checks = importlib.util.module_from_spec(module_spec)
    module_spec.loader.exec_module(checks)
    rows = load(ROOT / migration.REGISTRY)['releases']
    name = str((HERE / 'source-history.tar.gz').relative_to(ROOT))
    index, = (i for i, row in enumerate(rows) if row['evidence'] == name)
    row = rows[index]
    build = ROOT / 'build'
    build.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=build) as tmp:
        source = Path(tmp) / row['release']
        migration_fixtures.extract_runtime(index, source)
        writer = json.loads(subprocess.check_output([sys.executable, '-IB', parent, '--old-writer', source]))
        assert writer['runtime'] == row['runtime_sources']
        return dict(commit=row['source_commit'], source_map_sha256=store.digest(writer['runtime']),
                    **checks.verify_anchor(source, writer))


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--write-upgrade', type=Path)
    args = ap.parse_args()
    wire()
    result = upgrade()
    if args.write_upgrade:
        args.write_upgrade.write_text(json.dumps(result, sort_keys=True, indent=2) + '\n')
    else:
        assert result == load(HERE / 'upgrade.json')
    print('PASS: two preflights, five real Chat calls, audio cache write/restore and project-tool round trip; four previous tasks and snapshot.')

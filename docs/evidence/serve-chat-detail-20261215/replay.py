"""Original Chat JSON and SSE, altered counts and a private read-only tool journal."""
from dataclasses import asdict
from hashlib import sha256
import gzip
import io
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PUBLIC = HERE.parent / 'serve-chat-usage-contract-20261211'


def cases():
    archive = (PUBLIC / 'managed.http.json.gz').read_bytes()
    assert sha256(archive).hexdigest() == json.loads((PUBLIC / 'managed.json').read_bytes())['wire_archive_sha256']
    rows = {}
    for role, records in json.loads(gzip.decompress(archive)).items():
        for kind, raw in records.items():
            stream = raw.startswith('data:')
            end = json.loads(raw.split('data: ')[-2] if stream else raw)
            original = end['usage']
            encoded = json.dumps(original, separators=(',', ':'))
            assert raw.count(encoded) == 1
            prefix = role + '/' + kind + '/'

            def add(label, usage, *, valid=False):
                value = json.dumps(usage, separators=(',', ':'))
                value = value.replace('"integer-token"', '10e-1').replace('"rounded-token"', '1.00000000000000000001')
                rows[prefix + label] = dict(wire=raw.replace(encoded, value), stream=stream, valid=valid)

            add('original', original, valid=True)
            assert rows[prefix + 'original']['wire'] == raw
            prompt = original.get('prompt_tokens_details', {})
            output = original.get('completion_tokens_details', {})
            for key, token in (('detail', 1), ('integer', 'integer-token'), ('rounded', 'rounded-token')):
                add(key, dict(original, prompt_tokens_details=dict(prompt, text_tokens=token,
                    image_tokens=0, cache_write_tokens=1), completion_tokens_details=dict(output, text_tokens=1)),
                    valid=key != 'rounded')
            add('image_negative', dict(original, prompt_tokens_details=dict(prompt, image_tokens=-1)))
            add('cache_bool', dict(original, prompt_tokens_details=dict(prompt, cache_write_tokens=True)))
            add('text_overflow', dict(original, completion_tokens_details=dict(output,
                text_tokens=original['completion_tokens'] + 1)))
            add('unsafe_total', dict(original, prompt_tokens=2**53 - 1,
                total_tokens=2**53 - 1 + original['completion_tokens']))
            if not prompt:
                add('prompt_null', dict(original, prompt_tokens_details=None))
            if not output:
                add('completion_null', dict(original, completion_tokens_details=None))
    return rows


def clients(directory):
    sys.path.insert(0, str(directory))
    import chat_client as chat
    assert Path(chat.__file__).parent == directory
    results = {}
    for key, row in cases().items():
        raw = io.BytesIO(row['wire'].encode())
        try:
            result = (chat.read_sse if row['stream'] else chat.read_json)(raw)
            results[key] = [result.finish_reason, result.usage]
        except chat.ProtocolError:
            results[key] = 'rejected'
    return results


def journals(directory):
    sys.path[:0] = [str(directory), str(ROOT / 'tools/examples')]
    import test_tool_recovery as fixture
    for module in (fixture.client, fixture.recovery):
        assert Path(module.__file__).parent == directory
    results = {}
    rows = cases()
    for key, row in rows.items():
        if '/request_tool/' not in key:
            continue
        test = fixture.RecoveryContracts()
        test.setUp()
        try:
            # A resumable request must use an ID owned by its caller. Keep the
            # unaltered automatic ID for the separate wire reader controls.
            clean = rows[key.rsplit('/', 1)[0] + '/original']['wire']
            parsed = fixture.client.read_json(io.BytesIO(clean.encode()))
            target = test.request['request_id']
            test.request['tools'][0]['function']['name'] = parsed.message['tool_calls'][0]['function']['name']
            test.submitted()
            raw = row['wire'].replace(json.dumps(parsed.id), json.dumps(target))
            (test.directory / 'round-00-wire.bin').write_bytes(raw.encode())
            test.save('round-00-response.json', dict(asdict(parsed), id=target, usage=json.loads(raw)['usage']))
            result = test.inspect()
            results[key] = [result['state'], len(result.get('pending_tool_calls', []))]
        finally:
            test.doCleanups()
    return results


if __name__ == '__main__':
    action = dict(wire=clients, journal=journals)
    print(json.dumps(action[sys.argv[1]](Path(sys.argv[2]).resolve()), indent=2))

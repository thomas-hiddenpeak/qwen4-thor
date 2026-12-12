"""Compare the two native adapters against the captured Assistant message."""
import gzip
import hashlib
import json
from pathlib import Path
import tarfile

HERE = Path(__file__).resolve().parent
PARENT = HERE.parent / 'serve-assistants-terminal-release-20261213'


def cases():
    rows = {}
    with tarfile.open(PARENT / 'capacity.wire.tar.gz') as archive:
        for role in ('primary', 'fallback'):
            for size in ('primary', 'light'):
                prefix = f'{role}/{size}'
                sdk = json.load(archive.extractfile(prefix + '/sdk.json'))
                wire = json.loads(gzip.decompress(
                    archive.extractfile(prefix + '/http.json.gz').read()))
                requests = {r['name']: json.loads(r['request'])
                            for r in sdk['endpoint_receipts'] if r['request']}
                bot = json.loads(wire['assistant'])
                run = json.loads(wire['run'])
                msg = json.loads(wire['message'])
                first = requests['stream']['thread']['messages'][0]['content']
                following = requests['chat']['messages'][-1]['content']
                assert requests['assistant']['reasoning_effort'] == 'none'
                assert run['temperature'] == 0 and run['top_p'] == 0.75
                assert msg['id'] == sdk['message'] and msg['role'] == 'assistant'
                assert msg['incomplete_details']['reason'] == 'run_cancelled'
                refusal, = msg['content']
                assert refusal['type'] == 'refusal' and refusal['refusal']
                assert hashlib.sha256(refusal['refusal'].encode()).hexdigest() == sdk['partial_sha256']
                def text(value):
                    return {'type':'text', 'text':{'value':value, 'annotations':[]}}
                def user(value):
                    return {'role':'user', 'content':[text(value)]}
                variants = {
                    'initial':[user(first)],
                    'continued':[user(first), msg, user(following)],
                    'mixed_control':[user(first), dict(msg, content=[
                        text('first'), refusal, text('last')]), user(following)]}
                for name, history in variants.items():
                    direct = []
                    for item in history:
                        parts = [p if p['type'] == 'refusal' else
                                 {'type':'text', 'text':p['text']['value']}
                                 for p in item['content']]
                        direct.append({'role':item['role'], 'content':parts})
                    rows[prefix + '/' + name] = dict(
                        assistant=bot, request={'max_completion_tokens':768},
                        thread={'thread':{'id':msg['thread_id']}, 'messages':history},
                        chat=dict(model=bot['model'], enable_thinking=False,
                                  temperature=0, top_p=0.75, max_tokens=768,
                                  messages=direct))
    return rows


def verify():
    ins = cases()
    raw = json.loads(gzip.decompress((HERE/'native.json.gz').read_bytes()))
    assert raw.keys() == ins.keys() and len(ins) == 12
    for key, capture in ins.items():
        records = raw[key]
        before, partial, after = (records[k] for k in ('before', 'typed-only', 'after'))
        assert before['chat_prompt'] == partial['chat_prompt'] == after['chat_prompt']
        assert after['run_prompt'] == after['chat_prompt'] == before['run_prompt']
        assert partial['input'] == after['input']
        if key.endswith('/mixed_control'):
            assert partial['run_prompt'] != after['run_prompt']
            assert partial['run_prompt'].count('<|im_start|>assistant') == (
                after['run_prompt'].count('<|im_start|>assistant') + 2)
        else:
            assert partial['run_prompt'] == after['run_prompt']
        question = capture['thread']['messages'][0]['content'][0]['text']['value']
        assert question in after['run_prompt']
        if key.endswith('/initial'):
            assert before == partial == after
            continue
        parts = capture['thread']['messages'][1]['content']
        old = before['input'][1]['content']
        new = after['input'][1]['content']
        for source, replaced, kept in zip(parts, old, new, strict=True):
            if source['type'] == 'refusal':
                assert replaced == {'type':'input_text','text':source['refusal']}
                assert kept == source
            else:
                assert kept == replaced == {'type':'input_text','text':source['text']['value']}
        assert before['input'][0] == after['input'][0]
        assert before['input'][-1] == after['input'][-1]
    baseline = (HERE/'before.txt').read_text()
    checks = (HERE/'checks.txt').read_text()
    assert '[FAIL] assistant_next_run_keeps_refusals_in_thread_history' in baseline
    assert '[FAIL] responses_input_plain_text_empty_parts_and_refusal_order' in (HERE/'typed-only.txt').read_text()
    assert '14 tests, 14 passed, 0 failed, 0 skipped' in checks
    print('Four real cancellations replayed, with first-turn and mixed-content controls.')


if __name__ == '__main__':
    verify()

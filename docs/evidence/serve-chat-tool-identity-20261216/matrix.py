"""Compare extracted client files with the native tool history parser. No tool execution."""
import gzip
import io
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
WIRES = Path.cwd() / 'docs/evidence/serve-chat-usage-contract-20261211/managed.http.json.gz'


def examples():
    for role, row in json.loads(gzip.decompress(WIRES.read_bytes())).items():
        original = json.loads(row['request_tool'])['choices'][0]['message']['tool_calls'][0]
        yield role, 'function', original['function']['name'], original['id'], row['request_tool']
    wide = '界' * 85 + 'a'
    for kind in ('function', 'custom', 'legacy'):
        limit = wide if kind == 'function' else 'f-' * 32
        for label, name in [('limit', limit), ('extra', limit + 'a'), ('period', 'a.b'),
                            ('unicode', '工具'), ('control', 'a\x1f'), ('delete', 'a\x7f'),
                            ('newline', 'a\n'), ('zero', 'a\0b'), ('left', '<a'), ('right', 'a>')]:
            yield label, kind, name, 'a', None
        if kind != 'legacy':
            for label, value in [('id-limit', wide), ('id-extra', wide + 'x'),
                                 ('id-emoji', '🧰' * 64), ('id-emoji-extra', '🧰' * 64 + 'x')]:
                yield label, kind, 'test', value, None


def scenarios():
    for label, kind, name, call_id, recorded in examples():
        legacy = kind == 'legacy'
        value = {'input': '查询'} if kind == 'custom' else {'arguments': '{}'}
        content = dict(name=name, **value)
        call = dict(type=kind, id=call_id, **{kind: content})
        answer = dict(role='assistant', content=None)
        if legacy:
            answer['function_call'] = content
            result = dict(role='function', name=name, content='ok')
        else:
            answer['tool_calls'] = [call]
            result = dict(role='tool', tool_call_id=call_id, content='ok')
        finish = 'function_call' if legacy else 'tool_calls'
        model = 'qwen3.8-flash-next'
        meta = dict(id='chatcmpl-case', model=model, created=42)
        usage = dict(prompt_tokens=10, completion_tokens=2, total_tokens=12)
        for stream in (False, True):
            if stream and recorded:
                continue
            body = dict(model=model, messages=[dict(role='user', content='查询')], stream=stream)
            if legacy:
                body['functions'] = [dict(name=name)]
            else:
                body['tools'] = [dict(type=kind, **{kind: dict(name=name)})]
            if stream:
                body['stream_options'] = {'include_usage': True}
                parts = [dict(role='assistant')]
                for i, part in enumerate((name[:1], name[1:])):
                    payload = dict(name=part, **(value if i == 1 else {}))
                    if legacy:
                        parts.append(dict(function_call=payload))
                    else:
                        item = dict(index=0, **{kind: payload})
                        if not i:
                            item.update(id=call_id, type=kind)
                        parts.append(dict(tool_calls=[item]))
                events = []
                for delta in parts + [{}]:
                    item = dict(index=0, delta=delta, finish_reason=None if delta else finish, logprobs=None)
                    events.append(dict(meta, object='chat.completion.chunk', choices=[item], usage=None))
                events.append(dict(meta, object='chat.completion.chunk', choices=[], usage=usage))
                wire = ''.join('data: ' + json.dumps(ev) + '\n\n' for ev in events) + 'data: [DONE]\n\n'
            else:
                item = dict(index=0, message=answer, finish_reason=finish, logprobs=None)
                wire = recorded or json.dumps(dict(meta, object='chat.completion', usage=usage, choices=[item]))
            yield dict(case=f'{kind}-{label}-{"sse" if stream else "json"}', body=body, wire=wire, name=name,
                       key=name if legacy else call_id, messages=[answer, result])


def run(command, data):
    return subprocess.run(command, input=data.encode(), stdout=subprocess.PIPE, check=True).stdout


def main(client, native, plan, output):
    sys.path.insert(0, str(client / 'tools/examples'))
    import chat_client as reader
    cases = list(scenarios())
    inputs = ''.join(json.dumps(dict(messages=t['messages'])) + '\n' for t in cases)
    rows = run([native], inputs).decode().splitlines()
    assert len(cases) == len(rows)
    report = dict(cases=[t['case'] for t in cases], native=rows, python=[])
    for t in cases:
        wire = io.BytesIO(t['wire'].encode())
        parse = reader.read_sse if t['body']['stream'] else reader.read_json
        checks = []
        try:
            message = parse(wire)
            reader.validate_tool_selection(t['body'], message)
            validators = {t['name']: checks.append}
            calls = reader.prepare_tool_calls(message, validators, custom_validators=validators)
            assert len(calls) == 1 and calls[0].name == t['name'] and calls[0].call_id == t['key']
            assert reader.append_tool_results([], message, {t['key']: 'ok'}) == t['messages']
        except reader.ProtocolError:
            assert not checks
            report['python'].append(False)
        else:
            assert len(checks) == 1
            report['python'].append(True)
    for version in ('6.34.0', '7.47.0'):
        key = 'node-' + version
        cmd = [plan['node'], HERE / 'probe.mjs', client, plan['sdks'][key], version]
        report[key] = json.loads(run(cmd, json.dumps(cases)))
    output.write_text(json.dumps(report, indent=2) + '\n')
    print(len(rows), rows.count('ok'), {key: report[key].count(True) for key in ('python', 'node-6.34.0', 'node-7.47.0')})


if __name__ == '__main__':
    main(Path(sys.argv[1]), Path(sys.argv[2]), json.loads(Path(sys.argv[3]).read_bytes()), Path(sys.argv[4]))

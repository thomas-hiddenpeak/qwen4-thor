"""Compare extracted client files with the native tool history parser. No tool execution."""
import io
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent


def cases():
    limit = 'x:' + '界' * 2730
    yield from [('https', 'https://q4t.invalid/proof?x=1#a'), ('mailto', 'mailto:a@q4t.invalid'),
                ('custom', 'Project+1.2-a:资料🧰'), ('scheme', 'a:'), ('limit', limit),
                ('ascii-limit', 'x:' + 'a' * 8190), ('over', limit + 'a'),
                ('ascii-over', 'x:' + 'a' * 8191), ('relative', '/docs'),
                ('authority', '//q4t.invalid/'), ('digit', '4x:note'), ('minus', '-a:'),
                ('bad-name', 'test_v:1'), ('colon', ':1'), ('unicode', '甲:文'),
                ('nul', 'x:a\0b'), ('tab', 'x:a\tb'), ('space', 'x:a b'),
                ('newline', 'x:a\n'), ('del', 'x:a\x7f'), ('control', 'x:a\x1fb')]


def scenarios():
    for label, uri in cases():
        for legacy in (False, True):
            name = 'lookup'
            call = dict(name=name, arguments='{}')
            identifier = name if legacy else 'tool_id'
            tool = (dict(function_call=call) if legacy else
                    dict(tool_calls=[dict(type='function', id=identifier, function=call)]))
            finish = 'function_call' if legacy else 'tool_calls'
            annotations = [dict(type='url_citation', url_citation=dict(
                url=uri, title='资料', start_index=1, end_index=2))]
            answer = dict(role='assistant', content='答🌱', annotations=annotations, **tool)
            result = (dict(role='function', name=name, content='ok') if legacy else
                      dict(role='tool', tool_call_id=identifier, content='ok'))
            for stream in (False, True):
                model = 'qwen3.8-flash-next'
                meta = dict(id='chatcmpl-case', model=model, created=42)
                usage = dict(prompt_tokens=10, completion_tokens=2, total_tokens=12)
                body = dict(model=model, messages=[dict(role='user', content='查询')], stream=stream)
                if legacy:
                    body['functions'] = [dict(name=name)]
                else:
                    body['tools'] = [dict(type='function', function=dict(name=name))]
                if stream:
                    body['stream_options'] = {'include_usage': True}
                    delta = tool if legacy else dict(tool_calls=[dict(index=0, **tool['tool_calls'][0])])
                    events = []
                    for part in [dict(role='assistant'), dict(content='答'), dict(content='🌱'),
                                 dict(annotations=annotations), delta, {}]:
                        item = dict(index=0, delta=part, finish_reason=None if part else finish, logprobs=None)
                        events.append(dict(meta, object='chat.completion.chunk', choices=[item], usage=None))
                    events.append(dict(meta, object='chat.completion.chunk', choices=[], usage=usage))
                    wire = ''.join('data: ' + json.dumps(ev) + '\n\n' for ev in events) + 'data: [DONE]\n\n'
                else:
                    item = dict(index=0, message=answer, finish_reason=finish, logprobs=None)
                    wire = json.dumps(dict(meta, object='chat.completion', usage=usage, choices=[item]))
                yield dict(case=f'{label}-{finish}-{"sse" if stream else "json"}', body=body,
                           wire=wire, name=name, key=identifier, messages=[answer, result])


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

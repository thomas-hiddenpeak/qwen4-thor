"""Run on an unpacked handoff. The reference is the linked native CheckSchemaString."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent


def samples(root):
    folder = root/'tests/fixtures/schema_formats'
    for file in json.loads((folder/'identity.json').read_bytes())['files']:
        data = (folder/file['file']).read_bytes()
        assert sha256(data).hexdigest() == file['sha256']
        if file['file']=='LICENSE':continue
        for group in json.loads(data):
            for test in group['tests']:
                if isinstance(test['data'], str):
                    yield dict(schema=group['schema'], value=test['data'], expected=test['valid'], suite='pinned')
    for rule, valid, invalid in [
        (dict(format='date'), ['0000-02-29', '2000-02-29'], ['1900-02-29', '2000-02-29\n', '２０２４-01-01']),
        (dict(format='date-time'), ['2017-01-01T00:59:60.1+01:00', '1972-06-30t22:59:60-01:00'],
         ['2016-12-31T00:59:60+01:00', '2017-01-01T23:59:60Z', '0000-01-01T00:59:60+01:00']),
        (dict(format='time'), ['20:29:60-03:30', '23:59:60z'], ['23:59:60+00:01', '24:00:00Z', '23:00:00+24:00']),
        (dict(format='duration'), ['P0W', 'P2Y0M1DT2M1S'], ['P1Y2D', 'PT1H3S', 'PT', 'P1WT1H']),
        (dict(format='ipv4'), ['0.0.0.0'], ['127.0.0.01', '127.0.0.1\x00']),
        (dict(format='ipv6'), ['::ffff:192.0.2.1'], ['fe80::1%lo', '::1\x00', '::ffff:192.00.2.1']),
        (dict(format='uuid'), ['00000000-0000-0000-0000-000000000000'], ['00000000-0000-0000-0000-000000000000\n']),
        (dict(format='hostname'), ['123', 'XN--BCHER-KVA.test', 'a'*63, 'aa--abc'],
         ['a'*64, 'a..b', 'xn--a', 'xn--n3h.example', 'xn--e28h.example']),
        (dict(format='email'), ['"a@b"@example.test', r'"foo\"bar"@[ipV6:::1]', 'a@[tag:x]', 'a'*64+'@example.test'],
         ['a@[tag-:x]', 'x@[ipv6:wrong]', 'a'*65+'@example.test', 'a..b@test', 'a@[tag:a\\b]']),
        (dict(pattern=r'^doc\.md$'), ['doc.md'], ['docXmd','doc.md\n']),
        (dict(pattern=r'^\$$'), ['$'], ['a']),
        (dict(format='hostname', pattern=r'^a\.b$'), ['a.b'], ['axb', 'example.org']),
    ]:
        for value in valid+invalid:
            yield dict(schema={'type':'string', **rule}, value=value, expected=value in valid, suite='extra')


def wire(case):
    params = dict(type='object', properties={'v':case['schema']}, required=['v'], additionalProperties=False)
    tool = dict(name='read', parameters=params, strict=True)
    args = json.dumps(dict(v=case['value']))
    call = dict(id='call_x', type='function', function=dict(name='read', arguments=args))
    return dict(request=dict(tools=[dict(type='function', function=tool)], tool_choice='required'),
                result=dict(message=dict(role='assistant',content=None,tool_calls=[call]), finish_reason='tool_calls'),
                body=dict(text=dict(format=dict(type='json_schema',name='result',schema=params,strict=True))),
                resource=dict(object='response', id='resp_x', status='completed',output=[
                    dict(type='message',role='assistant', status='completed',content=[dict(type='output_text',text=args)])]))


def run(command, rows):
    data = ''.join(json.dumps(row)+'\n' for row in rows)
    return [json.loads(s) for s in subprocess.check_output(command,input=data,text=True).splitlines()]


def compare(root, package, node, binary):
    sys.path[:0] = [str(package/'tools/examples'),str(package/'tools/serve_responses')]
    import chat_client as chat
    import stream_client as stream
    cases = list(samples(root))
    expected = [row['expected'] for row in cases]
    reference = run([binary], cases)
    assert reference == expected, [(i, cases[i]) for i,(x,y) in enumerate(zip(reference,expected)) if x!=y]
    rows = [wire(c) for c in cases]
    def accepts(test, error):
        try:
            test()
        except error:
            return False
        return True
    py = [(accepts(lambda: chat.validate_tool_selection(row['request'],SimpleNamespace(**row['result'])),chat.ProtocolError),
           accepts(lambda: stream.read_response_resource(row['resource'],request=row['body']),stream.ResponseStreamProtocolError))
          for row in rows]
    js = run([node,HERE/'compare.mjs',package],rows)
    report = dict(total=len(cases), positives=sum(reference),pinned=sum(c['suite']=='pinned' for c in cases),
                  pinned_positive=sum(c['suite']=='pinned' and c['expected'] for c in cases),
                  vectors=sha256(json.dumps(cases,sort_keys=True).encode()).hexdigest(),checks={})
    for lang, answers in [('python',py), ('node',js)]:
        assert len(answers)==len(cases)
        for i,api in enumerate(['chat_tool','responses_text']):
            wrong = [j for j,a in enumerate(answers) if a[i]!=reference[j]]
            report['checks'][lang+'_'+api] = dict(rejected_valid=sum(reference[j] for j in wrong),
                allowed_invalid=sum(not reference[j] for j in wrong),indices=wrong)
            if 0<len(wrong)<20:
                print(lang,api,[(j,cases[j]['value']) for j in wrong],file=sys.stderr)
    return report


if __name__ == '__main__':
    print(json.dumps(compare(*map(Path,sys.argv[1:])), indent=2))

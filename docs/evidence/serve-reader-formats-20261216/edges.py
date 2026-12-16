"""Additional Unicode, address and leap-second boundaries, cross-checked by native code."""
from pathlib import Path
from types import SimpleNamespace
from hashlib import sha256
from datetime import date,timedelta
import json
import sys

here=Path(__file__).resolve().parent
sys.path.insert(0,str(here))
from compare import wire,run


def corpus():
    # Punycode carries the unprocessed label. Do not prefilter with the IDNA codec.
    for c in ['a','1','0','א','ب','中','ی','δ','व','я','ᢣ','ᠴ','١','क्','ڪ','カ','あ','가']:
        for n in ['·','\u200c','\u200d','\u200e','͵','׳','״','・','٠','۰','β','ṡ','\u302e','\u0640','\u034f','\u09be','\u0300','ß','ㅡ','ᄀ','☃','💻','Ⅰ','ⓣ','\u0600']:
            for word in (c+n+c,n+c,c+n):
                yield 'hostname','xn--'+word.encode('punycode').decode()
    for name in ['-aé','éa-','a–bb','א1','1א','א-א','ا0','ا٠0','ا٠١','ا1ب','אa','1٠','aאa','a\u200c','क्\u200cष','b--é','aa--é','%z','זaֵ','\U0001d165','\U0001d242']:
        yield 'hostname','xn--'+name.encode('punycode').decode()
    for i in range(128):
        yield 'email','"a'+chr(i)+'b"@test'
        yield 'email','"a\\'+chr(i)+'b"@test'
        yield 'email','a@[abc:'+chr(i)+']'
    for day in ('1972-06-30','1983-06-30','1994-06-30','2016-12-31','2017-12-31','2023-12-31'):
        for minute in range(-1439,1440,61):
            hours,minutes=divmod(abs(minute),60)
            at=(1439+minute)%1440
            local=date.fromisoformat(day)+timedelta(days=(1439+minute)//1440)
            sign='-' if minute<0 else '+'
            yield 'date-time',f'{local}t{at//60:02}:{at%60:02}:60.123{sign}{hours:02}:{minutes:02}'
    for x in ('0001-01-01T00:00:60+00:01','9999-12-31T23:58:60-00:01'):
        yield 'date-time',x
    for x in ('P'+'1'*65536,'PT'+'0'*65536+'S','P'+'1'*65536+'Y2D'):
        yield 'duration',x


def check(package,node,binary):
    sys.path[:0]=[str(package/'tools/examples'),str(package/'tools/serve_responses')]
    import chat_client as chat
    import stream_client as stream
    rows=[dict(schema=dict(type='string',format=k),value=v) for k,v in dict.fromkeys(corpus())]
    target=run([binary],rows)
    fixtures=[wire(c) for c in rows]
    def accepts(test,error):
        try:
            test()
        except error:
            return False
        return True
    py=[(accepts(lambda:chat.validate_tool_selection(row['request'],SimpleNamespace(**row['result'])),chat.ProtocolError),
         accepts(lambda:stream.read_response_resource(row['resource'],request=row['body']),stream.ResponseStreamProtocolError))
        for row in fixtures]
    js=run([node,here/'compare.mjs',package],fixtures)
    assert len(py)==len(js)==len(target)==len(rows)
    errors={}
    for lang, results in [('python',py),('node',js)]:
        bad=[i for i,r in enumerate(results) if r[0]!=target[i] or r[1]!=target[i]]
        for i in bad[:10]:
            v=rows[i]['value']
            if v.startswith('xn--'):
                v=ascii(v[4:].encode().decode('punycode'))
            print(lang,i,repr(v[:80]),target[i],results[i],file=sys.stderr)
        errors[lang]=len(bad)
    return dict(cases=len(rows),valid=sum(target),invalid=target.count(0),oracle=sha256(bytes(target)).hexdigest(),errors=errors)


if __name__=='__main__':
    print(json.dumps(check(*map(Path,sys.argv[1:])),indent=2))

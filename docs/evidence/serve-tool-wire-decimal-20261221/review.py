"""Cases found in review. Exercise whole SDKs with real JSON and event frames."""
from copy import deepcopy
import gzip
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from cases import fixture,wire


def examples():
    data = fixture()
    base = {row['name']:row for row in data['rows']}
    out = []
    for execution in ('client','server'):
        for token, ok in [('17',True),('17e0',True),('17.00000000000000001',False),('true',False)]:
            row = deepcopy(base['append/tool_search_call/match'])
            page = json.loads(row['raw'])
            page['data'][0].update(execution=execution,arguments='@number@')
            row['saved'][0].update(execution=execution,arguments=17)
            row.update(raw=wire(page,token), name='scalar/'+execution+'/'+token,valid=ok)
            out.append(row)

    def change(source, name, key, original, new):
        row = deepcopy(base[source+'/match'])
        row.update(name=source+'/'+key+'/'+name,valid=name=='same')
        family = source.split('/')[1]
        def edit(body, value):
            if key=='tool_search':
                body['tools'] = [dict(type='tool_search', execution='client',
                                      parameters=dict(type='number', minimum=value))]
            elif key in ('max_tool_calls','parallel_tool_calls'):
                body[key] = value
            elif family=='text':
                body['text']['format'][key] = value
            else:
                tool = body['tools'][0]
                if family=='namespace':
                    tool = tool['tools'][0]
                tool[key] = value
        edit(row['request'],original)
        if not row['request'].get('stream'):
            reply = json.loads(row['raw'])
            edit(reply,'@number@')
            row['raw'] = wire(reply,new)
        else:
            lines = []
            for line in row['raw'].split('\r\n'):
                if line.startswith('data: {'):
                    event = json.loads(line[6:])
                    if 'response' in event:
                        terminal = event['response']['status']=='completed'
                        edit(event['response'],'@number@' if terminal else original)
                        line = 'data: '+(wire(event,new) if terminal else json.dumps(event))
                lines.append(line)
            row['raw'] = '\r\n'.join(lines)
        out.append(row)

    for action in ('retrieve','beta-recover','stream-regular','resume-zero'):
        for family in ('output','namespace','text'):
            for name,value in [('same','true'),('int','1'),('float','1.0'),('string','"true"')]:
                change(action+'/'+family,name,'strict',True,value)
        for flag in ('async','defer_loading','parallel_tool_calls'):
            for name,value in [('same','false'),('int','0'),('string','"false"')]:
                change(action+'/output',name,flag,False,value)
        for name,value in [('same','1'),('rounded','1.00000000000000001'),('bool','true'),('string','"1"')]:
            change(action+'/output',name,'max_tool_calls',1,value)
        for name,value in [('same','17e0'),('rounded','17.00000000000000001'),('different','17.01')]:
            change(action+'/output',name,'tool_search',17,value)

    for tag,number in [('same','17.0'),('rounded','17.00000000000000001'),('zero','-0.0')]:
        def directory(identity, minimum):
            schema = dict(type='object',properties=dict(n=dict(type='number',minimum=minimum)))
            return dict(type='mcp_list_tools',id=identity,server_label='docs',
                        tools=[dict(name='read',input_schema=schema)])
        for action in ('append','retrieve','beta-recover'):
            if action=='append':
                row = deepcopy(base['append/tool_search_call/match'])
                reply = json.loads(row['raw'])
                row.update(saved=None,request=dict(items=[directory(row['id'],0 if tag=='zero' else 17)]))
                reply['data'] = [directory(row['id'],'@number@')]
            else:
                row = deepcopy(base[action+'/output/match'])
                reply = json.loads(row['raw'])
                server = dict(type='mcp',server_label='docs',server_url='https://q4t.invalid')
                row['request']['tools'] = reply['tools'] = [server]
                reply['output'].append(directory('list_read','@number@'))
            row.update(name=action+'/mcp/'+tag,valid=tag!='rounded',raw=wire(reply,number))
            out.append(row)
    assert len(out)==len({r['name'] for r in out})==129
    return dict(rows=out,capabilities=data['capabilities'])

FIRST = '1eccfe45ce01a762c10ae0ff4b7f1e8ca65f81cf32db9531bb1336d3350df92b'
OBSERVED = HERE/'review.json.gz'


def capture(settings,work):
    import subprocess, tarfile
    from concurrent.futures import ThreadPoolExecutor
    from hashlib import sha256
    from verify import VERSIONS
    sample = json.dumps(examples()).encode()
    data = {}
    for label in ('first','new'):
        archive = work/(label+'.tar.gz')
        digest = sha256(archive.read_bytes()).hexdigest()
        with tarfile.open(archive) as tar:
            files = [item for item in tar if item.isfile()]
            assert len(files)==8
            for item in files:
                assert tar.extractfile(item).read()==(work/label/item.name).read_bytes()
        data[label] = dict(sha256=digest)
    def test(key):
        label,version = key
        python = version.startswith('python-')
        root = work/label
        command = [settings[version],'-IB',HERE/'read.py',root] if python else [
            'node',HERE/'read.mjs',root,settings[version]]
        return json.loads(subprocess.check_output(command,input=sample,timeout=90))
    keys = [(label,v) for label in data for v in VERSIONS]
    with ThreadPoolExecutor(max_workers=3) as pool:
        for (label,v),result in zip(keys,pool.map(test,keys),strict=True):
            data[label][v] = result
    OBSERVED.write_bytes(gzip.compress(json.dumps(data,sort_keys=True,separators=(',',':')).encode(),mtime=0))


def check():
    from collections import Counter
    from verify import VERSIONS,request
    rows = examples()['rows']
    data = json.loads(gzip.decompress(OBSERVED.read_bytes()))
    assert data['first']['sha256']==FIRST
    assert data['new']['sha256']==json.loads((HERE/'readback.json').read_bytes())['final_archive_sha256']
    counts = Counter()
    for version in VERSIONS:
        first,final = (data[k][version] for k in ('first','new'))
        assert first['version']==final['version']==version.split('-')[1]
        for api in (('node',) if version.startswith('node-') else ('sync','async_')):
            assert first[api].keys()==final[api].keys()=={row['name'] for row in rows}
            for row in rows:
                k,ok = row['name'],row['valid']
                before,after = first[api][k],final[api][k]
                assert before[1]==after[1]==request(row,version)
                assert after[0]==('ok' if ok else 'read'),(version,k,after[0])
                if row['action']=='resume':
                    assert after[2:]==([9,True] if ok else [1,False]),(version,k,after[2:])
                else:
                    assert after[2:]==[None,None]
                counts['accepted' if ok else 'rejected'] += 1
                if (before[0]=='ok')!=ok:
                    counts['false_reject' if ok else 'false_accept'] += 1
                    counts['false_terminal'] += int(before[3] is True)
    assert counts==dict(accepted=420,rejected=870,false_accept=546,false_terminal=134,false_reject=2)
    intermediate = json.loads(gzip.decompress((HERE/'early-2.8.1.json.gz').read_bytes()))
    assert intermediate['sha256']=='c778f2c93cfdbd377c98b28f3db76ba5090d5d9af8e7cb1fd62b388e31d8f58a'
    for api in ('sync','async_'):
        early = intermediate['python-2.8.1'][api]
        final = data['new']['python-2.8.1'][api]
        assert {k for k in early if early[k][0]!=final[k][0]}=={
            row['name'] for row in rows if row['name'].endswith('/tool_search/same')}
        for tag in ('different','rounded'):
            k = 'resume-zero/output/tool_search/'+tag
            assert early[k][2:]==[0,False] and final[k][2:]==[1,False]
    print('1290 paired review cases',dict(counts))


if __name__=='__main__':
    if len(sys.argv)==3:
        capture(json.loads(Path(sys.argv[1]).read_bytes()),Path(sys.argv[2]))
    check()

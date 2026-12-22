"""Check every recorded interruption, version transition and final publication."""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
VERSIONS = ('python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0')
CASES = ('same','decimal','metadata','usage','details','tier','report','charges')
V4,V5 = 'chat-release-v4','chat-release-v5'


def read(name):
    return json.loads((HERE/(name+'.json')).read_bytes())


def step(client,result,requests):
    return dict(client=client,result=result,requests=requests,reads=0)


def verify(side):
    current = side=='new'
    target = V5 if current else V4
    expected = []
    for kind,revision in [('plain',792),('typed',794)]:
        for change in CASES:
            i = len(expected)
            steps = []
            if current:
                if change in ('same','metadata','decimal'):
                    steps.append(step(VERSIONS[i%6],revision,1))
                else:
                    steps.append(step(VERSIONS[i%6],'lookup_unresolved',1))
                    steps.append(step(VERSIONS[(i+3)%6],revision,1))
                steps.append(step('current',revision,0))
            else:
                steps.extend([step('old',revision,1),step('old',revision,0)])
            expected.append(dict(writer=target,kind=kind,change=change,reads=1,
                                 sent=['tool-first','answer-first'],exit=73,steps=steps))
    saved = read(side)
    assert saved==expected and len(saved)==16
    assert sum(x['requests'] for row in saved for x in row['steps'])==(26 if current else 16)
    if current:
        for blocked in (False,True):
            assert {s['client'] for row in saved for s in row['steps']
                    if s['requests'] and (s['result']=='lookup_unresolved')==blocked}==set(VERSIONS)
    print(side,len(saved),'interruptions, one read and an offline reopen each')


def versions():
    saved = read('compat')
    assert saved['previous_sha256']=='47e6c6138261265a9a285a23a43798e8de023a94b1b77c45729da5ff3cbfc39a'
    expected = []
    for writer,reader in [(V4,V5),(V5,V4)]:
        for case in ('pending','lost-proof','complete'):
            for typed in (False,True):
                expected.append(dict(writer=writer,reader=reader,case=case,typed=typed,
                                     result='resumed' if reader==V5 else 'version-rejected',
                                     reader_requests=int(reader==V5 and case!='complete'),
                                     reads=1,final=794 if typed else 792))
    assert saved['rows']==expected and len(expected)==12
    print('version handoffs',len(expected))


if __name__=='__main__':
    if not __debug__:
        raise SystemExit('Enable Python assertions')
    device = read('device')
    assert device['arch']=='aarch64' and 'Thor' in device['model']
    verify('old')
    verify('new')
    versions()

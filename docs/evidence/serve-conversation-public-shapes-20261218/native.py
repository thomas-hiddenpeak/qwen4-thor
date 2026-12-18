"""Take public samples through the actual conversation handler in a private store."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PREVIOUS = HERE.parent/'serve-conversation-tool-receipts-20261218'
VECTORS = ROOT/'tests/fixtures/responses_items/sdk_vectors.json'


def examples():
    for v in json.loads(VECTORS.read_bytes())['vectors']:
        if v['shape'] == 'conversation_item' and v['accepted']:
            yield v['name'], v['input']
    yield 'shell', dict(type='shell_call_output', call_id='abc', output=[
        dict(stdout='ok', stderr='', outcome=dict(type='exit', exit_code=0))])
    yield 'patch', dict(type='apply_patch_call_output', call_id='abc', status='completed', output='saved')
    yield 'mcp', dict(type='mcp_list_tools', server_label='docs', tools=[
        dict(name='find', input_schema={'type':'object','properties':{'extra':{'type':'number'}}})])
    yield 'function', dict(type='additional_tools', role='user', tools=[
        dict(type='function',name='sum',parameters={'type':'object','properties':{'x':{'type':'number'}}})])
    yield 'file-search', dict(type='file_search_call', queries=['q'], status='completed',
        results=[dict(file_id='file_1',filename='README.md',score=0.1,text='match')])
    yield 'screenshot', dict(type='computer_call_output',call_id='c',
        output=dict(type='computer_screenshot', image_url='https://example.invalid/image'))
    yield 'reasoning', dict(type='reasoning',summary=[dict(type='summary_text', text='s')])
    yield 'logs', dict(type='code_interpreter_call',status='completed',code='print(1)',
        container_id='ct',outputs=[dict(type='logs',logs='1')])
    yield 'web-search', dict(type='web_search_call', status='completed',action=dict(
        type='search',query='q',sources=[dict(type='url',url='https://example.invalid')]))
    yield 'answer', dict(type='message',role='assistant',
        content=[dict(type='output_text',text='done',annotations=[])])
    yield 'safety', dict(type='computer_call',call_id='safe',status='completed',
        pending_safety_checks=[dict(id='op',code='a',message='ok')],action=dict(type='click',button='left',x=2,y=3))


def input_item(name, data):
    item = dict(data)
    if 'id' in item:
        item['id'] = 'arch_'+name.replace('-','_')
    if item['type'] == 'function_call_output':
        item.setdefault('call_id','function')
    return item


def collect(work, folder):
    probe = work/'probe'
    assert hashlib.sha256(probe.read_bytes()).hexdigest()==json.loads((PREVIOUS/'probe.json').read_bytes())['binary']
    base = '/v1/conversations'
    corrected = folder != 'native'
    failed = set()
    if corrected:
        prior='native' if folder=='corrected' else 'corrected'
        for line in (work/(prior+'.jsonl')).read_text().splitlines():
            record = json.loads(line)
            if record['status'] == 400:
                failed.add(record['label'].split('/')[0])
    with (work/(folder+'.jsonl')).open('x') as out, subprocess.Popen(
            [probe, work/folder], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as proc:
        def post(label, target, body, key=''):
            req = dict(scope='client:public',method='POST',target=target,body=json.dumps(body),key=key)
            print(json.dumps(req),file=proc.stdin,flush=True)
            status,code,raw=proc.stdout.readline().rstrip().split(' ',2)
            row = dict(label=label,target=target,body=body,key=key,status=int(status),code=code,reply=json.loads(raw))
            print(json.dumps(row),file=out,flush=True)
            return row
        for name, data in examples():
            if corrected and name not in failed:
                continue
            if corrected:
                data = dict(data, id='fixture')
                if folder == 'answer':
                    data['status']='completed'
                if data['type']=='additional_tools':
                    data['role']='developer'
            conv=post(name+'/create',base,{})
            assert conv['status']==200
            path=base+'/'+conv['reply']['id']+'/items'
            body=dict(items=[input_item(name,data)])
            result=post(name+'/item',path,body)
            if result['status'] != 200:
                print(name,data['type'],result['status'],str(result['reply'])[:75])
                continue
            item=result['reply']['data'][0]
            refs=dict(items=[dict(id=item['id'], type='item_reference')])
            view={'file-search':'file_search_call.results', 'screenshot':'computer_call_output.output.image_url',
                  'logs':'code_interpreter_call.outputs','web-search':'web_search_call.action.sources'}.get(name)
            query='?include%5B%5D='+view if view else ''
            key='lookup-'+name
            # References are appended to a separate conversation to keep item IDs unique.
            dest=post(name+'/dest',base,{})
            assert dest['status']==200
            target=base+'/'+dest['reply']['id']+'/items'+query
            first=post(name+'/original',target,refs,key)
            if first['status']!=200:
                print(name,'original',first['status'],str(first['reply'])[:75])
                continue
            replay=post(name+'/replay',target,dict(refs,q4t_replay_only=True),key)
            assert replay['status']==200 and first['reply']==replay['reply']
        proc.stdin.close()
        assert proc.wait(timeout=8)==0


if __name__=='__main__':
    for folder in (sys.argv[2:] or ['native','corrected','answer']):
        assert folder in ('native','corrected','answer')
        collect(Path(sys.argv[1]),folder)

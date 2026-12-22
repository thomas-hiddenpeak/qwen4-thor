"""Use the original program receipt and derive one changed fact per scenario."""
from copy import deepcopy
import gzip
import json
from pathlib import Path
import sys


def fixtures(evidence):
    captured = json.loads(gzip.decompress((evidence/'serve-program-choice-20261216/http.json.gz').read_bytes()))
    source = json.loads((evidence/'serve-storage-guard-release-20261216/issued.json').read_bytes())
    revision = source['publication']['publication_revision']
    assert revision==792
    first = json.loads(captured['dispatch']['body'])
    program,call = first['output']
    assert program['code'].strip()=='const r = await tools.read_release({}); text(r.revision);'
    assert call['name']=='read_release' and call['caller']==dict(type='program',caller_id=program['call_id'])
    assert call['arguments']=='{}'
    body = captured['answer']['request']
    result = body['input'][0]
    assert body['store'] is True and body['stream'] is True and body['max_tool_calls']==1
    assert body['previous_response_id']==first['id'] and result['call_id']==call['call_id']
    assert result['caller']==call['caller'] and result['output']==json.dumps(dict(revision=revision))
    rows = [json.loads(l[6:]) for l in captured['answer']['body'].splitlines() if l.startswith('data: {')]
    saved = json.loads(captured['saved']['body'])
    assert saved==rows[-1]['response'] and saved['output'][0]['call_id']==program['call_id']
    assert saved['output'][0]['result']==str(revision) and saved['output'][1]['content'][0]['text']==result['output']
    assert len(rows)==18 and rows[4]['type']=='response.output_item.added'

    def message(idx,phase,text,refused=False):
        # Keep the captured item ID and all locations for the final answer.
        base = rows[4:17]
        added,start,delta,last,part,done = map(deepcopy,[base[i] for i in (0,1,2,-3,-2,-1)])
        identifier = 'msg_comment' if phase=='commentary' else done['item']['id']
        if refused:
            start['part'] = dict(type='refusal',refusal='')
            part['part'] = dict(type='refusal',refusal=text)
            delta['type'] = 'response.refusal.delta'
            last['type'] = 'response.refusal.done'
            for e in (delta,last):
                e.pop('logprobs')
            last.pop('text')
            last['refusal'] = text
        else:
            part['part']['text'] = last['text'] = text
        done['item']['content'] = [deepcopy(part['part'])]
        delta['delta'] = text
        for e in (added,done):
            e['item'].update(id=identifier,phase=phase)
        group = [added,start,delta,last,part,done]
        for e in group:
            e['output_index'] = idx
            if 'item_id' in e:
                e['item_id'] = identifier
        return group

    lookups = ('recover','moved','stale','changed-work','changed-call','failed-get','drop','extra-recovered')
    conflicts = ('mismatch','failed-program','truncated-program')
    plan = {}
    for rule in ('original','commentary','prose','declined','refusal','truncated','failed','string','fraction',
                 'duplicate','different','result','caller','partial','extra-program','extra-receipt',
                 'eof','after-terminal',*conflicts,*lookups):
        events = deepcopy(rows)
        terminal = events[-1]
        value = terminal['response']
        text = {'string':'{"revision":"792"}','fraction':'{"revision":792.0000000000000001}',
                'duplicate':'{"revision":700,"revision":792}','different':'{"revision":700}',
                'refusal':'No'}.get(rule,result['output'])
        if rule in ('commentary','prose','declined','refusal','string','fraction','duplicate','different'):
            prefix = {'commentary':'{"revision":700}', 'prose':'Checking the register.', 'declined':'No'}.get(rule)
            additions = []
            if prefix:
                additions += message(1,'commentary',prefix,rule=='declined')
                value['output'].insert(1,deepcopy(additions[-1]['item']))
            additions += message(len(value['output'])-1,'final_answer',text,rule=='refusal')
            value['output'][-1] = deepcopy(additions[-1]['item'])
            events[4:-1] = additions
        if rule.startswith(('truncated','failed')):
            value['completed_at'] = None
            if rule.startswith('truncated'):
                value.update(status='incomplete',incomplete_details=dict(reason='max_output_tokens'))
            else:
                value.update(status='failed',error=dict(code='server_error',message='failed'))
            terminal['type'] = 'response.'+value['status']
        if rule in ('caller','result'):
            for output in (value['output'][0],events[2]['item'],events[3]['item']):
                if rule=='caller':
                    output['call_id'] = 'call_prog_other'
                else:
                    output['result'] = '700'
        if rule=='partial':
            for item in (value['output'][0],events[2]['item'],events[3]['item']):
                item['status'] = 'incomplete'
        if rule in ('extra-program','extra-receipt','extra-recovered'):
            if rule=='extra-program':
                other = dict(value['output'][0],call_id='call_prog_other',id='prog_out_other')
            else:
                other = dict(type='function_call_output',id='fco_extra',call_id='call_other',
                             name='read_release',status='completed',output='{"revision":700}')
            value['output'].insert(1,other)
            for e in events[4:-1]:
                e['output_index'] = 2
            events[4:4] = [dict(e,output_index=1,item=deepcopy(other)) for e in events[2:4]]
        if rule in ('failed-program','truncated-program','failed-get','changed-work'):
            value['output'][0]['result'] = '700'
        if rule=='changed-call':
            value['output'][0]['call_id'] = 'call_prog_other'
        if rule=='moved':
            value['id'] = 'resp_other'
        if rule in ('mismatch','stale'):
            value['output'][-1]['content'][0]['text'] = '{"revision": 700}'
        if rule=='eof' or rule in lookups:
            events.pop()
        if rule=='extra-recovered':
            events = events[:4]  # The extra receipt appears only in the GET.
        if rule=='after-terminal':
            events.append(dict(type='response.keep_alive'))
        for n,e in enumerate(events):
            e['sequence_number'] = n
        plan[rule]=dict(saved=value,events=events,stream_only=rule in ('eof','after-terminal',*conflicts),
                        lookup=rule in lookups)
    assert plan['original']['saved']==saved and plan['original']['events']==rows
    return dict(request=body,parent=first,initial=captured['dispatch']['request'],id=saved['id'],
                revision=revision,plan=plan)


if __name__=='__main__':
    print(json.dumps(fixtures(Path(sys.argv[1]))))

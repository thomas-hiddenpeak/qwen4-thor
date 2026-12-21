"""Derive first-turn variants from a real release lookup. The second turn is unchanged."""
from copy import deepcopy


def cases(call):
    original, = call['output']
    result = dict(type='function_call_output', id='out_1', call_id='other',
                  output='{"publication_revision":0}', status='completed')
    intro = dict(type='message', id='msg_intro', role='assistant', status='completed',
                 content=[dict(type='output_text', text='Checking.', annotations=[], logprobs=[])])
    for path, label, mode, items, expected in [
        ('direct','other','plain',[result,original],'fixed'),
        ('lost','other','typed',[original,result],'fixed'),
        ('poll','other','typed',[result,original],'fixed'),
        ('lost','agent','plain',[dict(intro,agent=dict(agent_name='worker')),original],'fixed'),
        ('lost','same','typed',[original,dict(result,call_id=original['call_id'])],'invalid'),
        ('poll','duplicate','plain',[original,dict(original,id='fc_other',call_id='another')],'invalid'),
        ('direct','missing','typed',[result],'invalid'),
        ('lost','refusal','plain',[dict(intro,content=[dict(type='refusal',refusal='declined')])],'refused'),
        ('direct','intro','typed',[intro,original],'ok'),
        ('lost','commentary','plain',[dict(intro,phase='commentary'),original],'ok'),
        ('poll','clean','plain',[original],'ok'),
        ('lost','clean','typed',[original],'ok'),
    ]:
        yield path+'/'+label,dict(typed=mode=='typed',items=deepcopy(items),expected=expected)

"""Numeric spellings for a history turn, its stored projection, a reply and its metadata receipt."""
from copy import deepcopy
from pathlib import Path
import gzip
import json

HERE = Path(__file__).resolve().parent
TRACE = HERE.parent/'serve-chat-mixed-history-20261212/http.json.gz'
TEXT = 'A北🌱e\u0301'
PARTS = [dict(type='text',text='A北'),dict(type='refusal',refusal='🌱'),dict(type='text',text='e\u0301')]
TOKENS = {
    'integer': ('1','5'), 'decimal': ('1.0','5.00'), 'exponent': ('1e0','5E+0'),
    'trailing': ('100e-2','0.50e1'), 'zero': ('-0.0','0e3'), 'empty': ('5.0','5'),
    'start': ('1.0','2'), 'end': ('0','2.0'), 'fraction': ('1.5','4'),
    'fraction-end': ('0','4.5'), 'rounded': ('1.00000000000000001','3'),
    'rounded-end': ('1','4.99999999999999999'), 'underflow': ('1e-400','2'),
    'negative-tiny': ('-1e-400','0'), 'negative': ('-1','3'), 'reversed': ('3','2'),
    'past': ('0','6'), 'bool': ('false','2'), 'bool-end': ('1','true'),
    'null': ('null','2'), 'null-end': ('1','null'), 'string': ('"1"','3'),
    'huge': ('0','1e99'), 'saved-end': ('30e0','40.0'), 'past-saved': ('0','41')}


def cases():
    trace = json.loads(gzip.decompress(TRACE.read_bytes()))
    saved = [json.loads(r['body']) for r in trace[3:5]]
    cid = trace[3]['path'].split('/')[4]
    source = trace[1]['request']['messages'][1]
    assert source['content']==saved[0]['data'][1]['original_content_parts']
    for name,(start,end) in TOKENS.items():
        def encode(value):
            return json.dumps(value,ensure_ascii=False).replace('"#start"',start).replace('"#end"',end)
        def ref(a,b):
            return dict(type='url_citation',url_citation=dict(url='x:report',title='登记',start_index=a,end_index=b))
        refs = [ref(0,1),ref('#start','#end')]
        message = dict(role='assistant',content=TEXT,annotations=refs)
        pages = deepcopy(saved)
        pages[0]['data'][1]['annotations'] = refs
        base = dict(id='audit',model='qwen3.8-flash-next',created=42)
        usage = dict(prompt_tokens=2,completion_tokens=1,total_tokens=3)
        reply = dict(base,object='chat.completion',usage=usage,metadata=dict(topic='audit'),
                     choices=[dict(index=0,message=message,finish_reason='stop')])
        def chunk(delta,finish=None):
            return dict(base,object='chat.completion.chunk',
                        choices=[dict(index=0,delta=delta,finish_reason=finish)],usage=None)
        stream = [chunk(dict(role='assistant',content='')),chunk(dict(content=TEXT)),
                  chunk(dict(annotations=refs[:1])),chunk(dict(annotations=refs[1:])),chunk({},'stop'),
                  dict(base,object='chat.completion.chunk',choices=[],usage=usage)]
        yield name,dict(plain=encode(message),mixed=encode(dict(message,content=PARTS)),
                        saved=encode(dict(source,annotations=refs)),pages=encode(pages),cid=cid,
                        reply=encode(reply),sse=''.join('data: '+encode(e)+'\n\n' for e in stream)+'data: [DONE]\n\n')

"""Exercise the actual launch workflow with controlled responses, no service."""
from pathlib import Path
from unittest.mock import patch
import sys,json,base64,gzip,tempfile
from io import BytesIO
e=Path(__file__).resolve().parent
root=e.parents[2]
s=root/'build'/e.name
s.mkdir(parents=True,exist_ok=True)
sys.path[:0]=[str(e),str(root)]
import business as b
first=json.load(gzip.open(e/'first-http.json.gz'))['exchanges']
payload={row['name']:base64.b64decode(row['response']) for row in first}
payload['migrate']=(e.parent/'serve-tool-stream-20261108/business-01/parallel.wire').read_bytes()
for label,text in [('answer','2560'),('both','MODEL.md, ARCHITECTURE.md')]:
    data=json.loads(payload['json'])
    data['choices'][0].update(message=dict(role='assistant',content=text),finish_reason='stop')
    payload[label]=json.dumps(data).encode()
expected=('json','stream','answer','migrate','both')
order=[]
class LocalReply(BytesIO):
    status=200
    def request(self,method,path,body,headers):
        assert path=='/v1/chat/completions' and method=='POST'
        assert body not in [base64.b64decode(row['request']) for row in first]
        name=expected[len(order)];order.append(name)
        self.mime='text/event-stream' if json.loads(body).get('stream') else 'application/json'
        self.write(payload[name]);self.seek(0)
    def getresponse(self):return self
    def getheader(self,header):return self.mime
with patch.object(b,'HTTPSConnection',lambda *a,**kw:LocalReply()),patch.object(b.ssl,'create_default_context',lambda **kw:None):
    with tempfile.TemporaryDirectory(dir=s) as d:
        status=b.run(0,None,{'alpha':'test'},'qwen3.8-flash-next',None,Path(d))
assert status['correct'] and tuple(order)==expected
assert b.LIVE==expected
print('PASS offline transport only. No GPU. All five outgoing requests differ from previous attempts.')

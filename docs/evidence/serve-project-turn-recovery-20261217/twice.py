"""Two distinct interruptions. Only attempt the read after checking every known call."""
from pathlib import Path
import sys,hashlib,json
from unittest.mock import patch
import tempfile
root=Path.cwd()
sys.path.insert(0,str(root))
from tools.examples import response_project_receipt as m
from tools.examples.test_response_project_receipt import RecordedChat
with tempfile.TemporaryDirectory(dir=root/'build') as tmp:
    client=RecordedChat()
    path=Path(tmp)/'job'
    def job():return m.ChatReleaseLookup(path,client.api,**client.options)
    replay=client.wire['tool-lookup']
    split='\r\n\r\n'
    call=json.loads(replay.split(split)[1][6:])['choices'][0]['delta']['tool_calls'][0]['id']
    with patch.object(m,'_read_revision',wraps=m._read_revision) as read:
        for name,limit in [('tool-first',1),('tool-lookup',2)]:
            client.wire[name]=split.join(client.wire[name].split(split)[:limit]+[''])
            try:
                obj=job()
                (obj.start if limit==1 else obj.resume)(capabilities=client.caps)
            except m.chat_client.ProtocolError:pass
            else:raise AssertionError('expected incomplete reply')
        assert not read.call_count
        client.wire['tool-lookup']=replay.replace(call,'changed_call')
        try:job().resume(capabilities=client.caps)
        except (m.chat_client.ProtocolError, AssertionError) as exc:err=type(exc).__name__
        else:raise AssertionError('changed call accepted')
        print(json.dumps(dict(call_id=call,changed='changed_call',received=[1,2],error=err,
            reads=read.call_count,claim=(path/'claim').exists(),source_sha256=hashlib.sha256(Path(m.__file__).read_bytes()).hexdigest()),indent=2))

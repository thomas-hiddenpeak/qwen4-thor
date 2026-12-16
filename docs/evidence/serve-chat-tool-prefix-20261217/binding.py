from pathlib import Path
from unittest.mock import patch
import json,sys,tempfile,hashlib
w=Path(__file__).resolve().parent
sys.path.insert(0,str(w.parents[2]))
from tools.examples import response_project_receipt as api
from tools.examples.test_response_project_receipt import RecordedChat
with tempfile.TemporaryDirectory(dir=api.store.ROOT/"build") as d:
    client=RecordedChat()
    root=Path(d)/'job'
    cut=client.wire['tool-first'].split('\r\n\r\n')
    client.wire['tool-first']='\r\n\r\n'.join(cut[:2]+[''])
    old=json.loads(cut[1][6:])['choices'][0]['delta']['tool_calls'][0]['id']
    assert old in client.wire['tool-lookup']
    client.wire['tool-lookup']=client.wire['tool-lookup'].replace(old,'different_call')
    def job():return api.ChatReleaseLookup(root,client.api,**client.options)
    with patch.object(api,'_read_revision',wraps=api._read_revision) as read:
        try: job().start(capabilities=client.caps)
        except api.chat_client.ProtocolError:pass
        else:raise AssertionError('truncated stream accepted')
        assert not read.call_count
        try: job().resume(capabilities=client.caps)
        except (api.chat_client.ProtocolError,AssertionError) as error:
            print(json.dumps(dict(previous=old,returned='different_call',exception=type(error).__name__,
                                  reads=read.call_count,claim=(root/'claim').exists(),source_sha256=hashlib.sha256(Path(api.__file__).read_bytes()).hexdigest())))

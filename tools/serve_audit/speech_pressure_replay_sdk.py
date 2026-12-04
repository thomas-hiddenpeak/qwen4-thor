"""Exercise six speech and Chat responses through one installed Python client."""
import hashlib
import json
from pathlib import Path
import sys
from urllib.parse import urlsplit

import openai

def main():
    cfg=json.load(sys.stdin)
    base=urlsplit(cfg["base"])
    assert base.scheme=="http" and base.hostname=="127.0.0.1" and base.path=="/v1"
    assert openai.__version__==cfg["version"]
    audio=Path(cfg["audio"]).read_bytes()
    rows=[]
    seen=[]
    def response(r):
        seen.append((r.status_code,r.request.method,r.request.url.path,r.headers.get("x-request-id")))
    with openai.DefaultHttpxClient(trust_env=False,timeout=10,event_hooks={"response":[response]}) as transport:
        client=openai.OpenAI(api_key="replay",base_url=cfg["base"],max_retries=0,timeout=10,http_client=transport)
        for kind in ("asr","chat","asr","tts","chat","tts"):
            try:
                if kind=="asr":
                    result=client.audio.transcriptions.create(model="qwen3-asr-0.6b",file=("asr_zh.wav",audio,"audio/wav"),language="zh",response_format="json").text
                elif kind=="tts":
                    with client.audio.speech.with_streaming_response.create(model="qwen3-tts-12hz-1.7b-customvoice",input="你好。",voice="vivian",response_format="wav") as stream:
                        result=hashlib.sha256(stream.read()).hexdigest()
                else:
                    result=client.chat.completions.create(model="qwen3.8-flash-next",messages=[{"role":"user","content":"Compute 17 + 25."}]).choices[0].message.content.strip()
                rows.append(dict(kind=kind,value=result))
            except openai.APIStatusError as exc:
                assert exc.status_code==503
                inner=exc.response.json()["error"]
                rows.append(dict(kind=kind,code=exc.code,type=inner["type"],exception=type(exc).__name__,sdk_status=exc.status_code))
    assert len(rows)==len(seen)==6
    for row,(status,method,path,trace) in zip(rows,seen,strict=True):
        row.update(status=status,method=method,path=path,trace=trace)
    print(json.dumps(dict(client="python-"+openai.__version__,rows=rows),ensure_ascii=False))

if __name__=="__main__":main()

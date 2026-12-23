"""Issue exactly one official SDK request and capture its bounded wire response."""
import hashlib
import io
import json
from pathlib import Path
import sys
from urllib.parse import urlsplit
import wave

import httpx
import openai

def main():
    source = sys.stdin.buffer.read(1_048_577)
    if len(source) > 1_048_576:
        raise ValueError("speech test input is too large")
    value = json.loads(source)
    base = urlsplit(value["base"])
    if (base.scheme != "http" or base.hostname != "127.0.0.1" or
            base.path != "/v1" or base.username or base.password or base.fragment or base.query):
        raise ValueError("expected the private managed loopback ingress")
    if openai.__version__ != "2.8.1" or httpx.__version__ != "0.28.1":
        raise ValueError("official SDK versions differ")
    sys.path.insert(0, str(Path(value["sdk_actor_directory"]).resolve(strict=True)))
    from transcription_sdk import Transport
    capture = Transport()
    received = []
    def response_headers(response):
        received.append((response.status_code, response.headers.get("x-request-id")))
    kind = value["kind"]
    endpoint = {"asr":"/audio/transcriptions", "tts":"/audio/speech", "chat":"/chat/completions"}[kind]
    with httpx.Client(transport=capture, trust_env=False, timeout=150,
                      event_hooks={"response":[response_headers]}) as transport:
        client = openai.OpenAI(base_url=value["base"], api_key=value["key"], max_retries=0, timeout=150, http_client=transport)
        summary = {}
        try:
            if kind == "asr":
                fixture = Path(value["fixture"])
                assert fixture.stat().st_size < 1_048_576
                with fixture.open("rb") as audio:
                    result = client.audio.transcriptions.create(model=value["model"], file=("asr_zh.wav",audio,"audio/wav"),
                                                                response_format="json", language="zh")
                summary["text"] = result.text
            elif kind == "tts":
                with client.audio.speech.with_streaming_response.create(model=value["model"], input="你好。", voice="vivian",
                                                                        response_format="wav") as response:
                    sound = response.read()
                if sound != b"".join(capture.wire):
                    raise ValueError("SDK changed the speech bytes")
                with wave.open(io.BytesIO(sound), "rb") as wav:
                    info = dict(channels=wav.getnchannels(), width=wav.getsampwidth(), rate=wav.getframerate(), frames=wav.getnframes())
                    pcm = wav.readframes(info["frames"])
                assert (info["channels"],info["width"],info["rate"]) == (1,2,24000)
                assert info["frames"] > 0 and len(pcm) == info["frames"]*2 and any(pcm)
                summary["audio"] = dict(info, pcm_sha256=hashlib.sha256(pcm).hexdigest())
            else:
                result = client.chat.completions.create(model=value["model"], temperature=0, max_completion_tokens=32,
                    extra_body={"enable_thinking":False}, messages=[{"role":"user","content":"Compute 17 + 25. Reply only with the decimal number."}])
                summary = dict(answer=result.choices[0].message.content.strip(), finish=result.choices[0].finish_reason)
        except openai.APIStatusError as err:
            raw = json.loads(err.response.content)
            summary = dict(error=raw["error"], sdk_exception=type(err).__name__)
    if len(capture.exchanges) != 1 or capture.exchanges[0] != {"method":"POST","url":value["base"]+endpoint} or len(received)!=1:
        raise RuntimeError("missing or repeated SDK request")
    status,request_id = received[0]
    if not isinstance(request_id,str) or not request_id.strip() or len(request_id)>256:
        raise RuntimeError("missing request ID")
    body = b"".join(capture.wire)
    if kind == "asr" and "error" not in summary:
        assert json.loads(body)["text"] == summary["text"]
    if kind == "chat" and "error" not in summary:
        assert json.loads(body)["choices"][0]["message"]["content"].strip() == summary["answer"]
    with Path(value["wire"]).open("xb") as fp:
        fp.write(body)
    print(json.dumps(dict(kind=kind, method="POST", endpoint=endpoint, status=status, request_id=request_id,
                          version=openai.__version__, bytes=len(body), sha256=hashlib.sha256(body).hexdigest(),
                          result=summary), ensure_ascii=False))

if __name__=="__main__":
    main()

"""Build the same frozen Chat requests for the SDKs, schemas and local verifier."""
from base64 import b64encode
from copy import deepcopy
import io
import wave

FIELDS = sorted("""
    audio frequency_penalty logit_bias logprobs max_completion_tokens max_tokens
    metadata modalities moderation n prediction presence_penalty prompt_cache_key
    prompt_cache_retention reasoning_effort safety_identifier seed service_tier
    stop store stream stream_options temperature top_p user verbosity
""".split())


def samples():
    png = ("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1Pe"
           "AAAADElEQVR4nGNgYPgPAAEDAQAIicLsAAAAAElFTkSuQmCC")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav:
        wav.setparams((1, 2, 16000, 0, 'NONE', ''))
        wav.writeframes(bytes(3200))
    inline = b64encode(b"Project record v1.").decode()
    return {
        "image": dict(type="image_url", image_url=dict(url="data:image/png;base64," + png)),
        "audio": dict(type="input_audio", input_audio=dict(data=b64encode(buf.getvalue()).decode(),
                                                           format="wav")),
        "file": dict(type="file", file=dict(filename="project.txt",
                                             file_data="data:text/plain;base64," + inline)),
        "reply": dict(role="assistant", content=None, audio=dict(id="audio_history_01")),
    }


def cases():
    rows = {}
    for group, sample in samples().items():
        human = dict(role="user", content="Read the record.")
        reply = dict(role="assistant", content="Received.")
        if group == "reply":
            reply = sample
        else:
            human["content"] = [dict(type="text", text=human["content"]), sample]
        request = dict(model="qwen3.8-flash-next",
                       messages=[human, reply, dict(role="user", content="What was it?")])
        rows[group + "/omitted"] = request
        for name in FIELDS:
            rows[group + "/" + name] = {**request, name: None}
        rows[group + "/all"] = {**request, **dict.fromkeys(FIELDS)}
        key = dict(image="url", audio="format", file="file_data", reply="id")[group]
        part = dict(image="image_url", audio="input_audio", file="file", reply="audio")[group]
        for mode in ("missing", "null"):
            bad = deepcopy(request)
            first, second, _ = bad["messages"]
            target = (second if group == "reply" else first["content"][1])[part]
            if mode == "missing":
                del target[key]
            else:
                target[key] = None
            rows[group + "/invalid-" + mode] = bad
    return rows

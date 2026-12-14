"""Run the Matroska request and response contracts offline using the installed SDK."""
from email.parser import BytesParser
import gzip
import json
from pathlib import Path

import openai

if openai.__version__.startswith("2."):
    import httpx
else:
    import httpx2 as httpx

HERE = Path(__file__).resolve().parent


def load(name):
    return json.loads(gzip.decompress((HERE / name).read_bytes()))


def main():
    raw, bodies = load("http.json.gz"), load("requests.json.gz")
    result = json.loads((HERE / "result.json").read_bytes())["business"]
    labels = ["upload", "duplicate_number", "disabled_all", "h264_response", "vp9_stream", "foreign", "stored"]
    seen = []

    def reply(request):
        label = labels[len(seen)]
        receipt = result["requests"][label]
        assert request.url.path == "/v1" + receipt["path"] and receipt["method"] == request.method
        assert request.headers["authorization"] == "Bearer " + receipt["tenant"]
        if label == "upload":
            mime = b"Content-Type: " + request.headers["content-type"].encode() + b"\r\n\r\n"
            fields = BytesParser().parsebytes(mime + request.content).get_payload()
            parts = {p.get_param("name", header="content-disposition"): p for p in fields}
            assert parts["file"].get_filename() == "clip.mkv"
            assert parts["file"].get_content_type() == "video/matroska"
            assert parts["file"].get_payload(decode=True) == clip
            assert parts["purpose"].get_payload() == "user_data"
        elif bodies[label] is not None:
            assert json.loads(request.content) == bodies[label]
        seen.append(label)
        return httpx.Response(receipt["status"], headers={"Content-Type": receipt["content_type"]},
                              content=raw[label].encode())

    clip = (HERE / "../../../tests/fixtures/file_video/default-second.mkv").read_bytes()
    with openai.OpenAI(api_key="alpha", base_url="https://fixture.invalid/v1", max_retries=0,
                       http_client=httpx.Client(transport=httpx.MockTransport(reply))) as sdk:
        item = sdk.files.create(file=("clip.mkv", clip, "video/matroska"), purpose="user_data")
        assert item.id == result["file_id"] and item.bytes == len(clip)
        for label in ("duplicate_number", "disabled_all"):
            try:
                sdk.responses.create(**bodies[label])
            except openai.BadRequestError as exc:
                assert exc.code == "invalid_file_video"
            else:
                raise AssertionError(label)
        direct = sdk.responses.create(**bodies["h264_response"])
        args = dict(bodies["vp9_stream"])
        options = args.pop("stream_options")
        with sdk.responses.create(**args, extra_body={"stream_options": options}) as stream:
            events = list(stream)
        assert [e.sequence_number for e in events] == list(range(result["events"]))
        assert events[-1].type == "response.completed"
        live = events[-1].response
        try:
            sdk.with_options(api_key="beta").responses.retrieve(live.id)
        except openai.NotFoundError as exc:
            assert exc.code == "object_not_found"
        else:
            raise AssertionError("Cross-tenant response visible")
        stored = sdk.responses.retrieve(live.id)
        assert stored.id == live.id == result["stored_id"] and direct.id != live.id
        text = "".join(e.delta for e in events if e.type == "response.output_text.delta")
        assert json.loads(direct.output_text) == result["answer"]
        assert json.loads(text) == json.loads(stored.output_text) == result["reverse_answer"]
        assert direct.usage.input_tokens == result["counts"]["h264"]
        assert live.usage.input_tokens == stored.usage.input_tokens == result["counts"]["vp9"]
    assert seen == labels
    print(json.dumps(dict(sdk="python-" + openai.__version__, seen=seen, events=len(events),
                          direct=json.loads(direct.output_text), answer=json.loads(text), stored=stored.id)))


if __name__ == "__main__":
    main()

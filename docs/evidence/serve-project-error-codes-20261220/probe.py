"""Compare redacted exception classes and request counts on the same fixture."""
import asyncio
from contextlib import AsyncExitStack
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path.cwd()))
from tools.examples import response_project_receipt as lookup
from tools.examples.test_response_project_receipt import AsyncChatTests, AsyncResponsesTests


async def probe(kind, mode, fault):
    chat = kind == "chat"
    case = AsyncChatTests() if chat else AsyncResponsesTests()
    async with AsyncExitStack() as cleanup:
        case.addCleanup = cleanup.callback
        case.addAsyncCleanup = cleanup.push_async_callback
        if chat:
            await case.asyncSetUp()
            rec = case.data
            wire = json.loads(rec.wire["answer-first"])
            if fault == "refused":
                wire["choices"][0]["message"]["refusal"] = "private-example"
            elif fault == "invalid":
                wire.update(model="other")
                wire["choices"][0]["message"]["refusal"] = "private-example"
            else:
                wire["choices"][0]["message"]["content"] = "793"
            rec.wire["answer-first"] = json.dumps(wire)
            log = rec.calls
        else:
            case.setUp()
            case.api.cut = 2
            log = case.api.requests
        job = case.job(sync=mode == "sync")
        start = False
        try:
            if mode == "sync":
                job.start(capabilities=case.caps)
            else:
                await job.start_async(capabilities=case.caps)
            raise AssertionError("unexpected proof")
        except Exception as first:
            if chat:
                error = first
            else:
                assert isinstance(first, lookup.responses.ResponseStreamProtocolError)
                start = True
        if start:
            rows = case.api.answer["output"]
            if fault == "refused":
                rows.insert(0, dict(type="message", id="msg_note", role="assistant", status="completed",
                                    phase="commentary", content=[dict(type="refusal", refusal="private-example")]))
            elif fault == "invalid":
                case.api.answer["model"] = "other"
            else:
                rows[0]["content"][0]["text"] = '{"publication_revision": 793}'
            try:
                if mode == "sync":
                    job.resume(capabilities=case.caps)
                else:
                    await job.resume_async(capabilities=case.caps)
                raise AssertionError("unexpected proof")
            except Exception as failure:
                error = failure
        assert isinstance(error, ValueError) and "private-example" not in str(error)
        assert not (case.root/"final").exists()
        classify = getattr(lookup, "release_lookup_error_code", lambda _: None)
        return dict(kind=kind, mode=mode, fault=fault, error=type(error).__name__,
                    message=str(error), code=classify(error), requests=[line[0] for line in log])


async def main():
    print(json.dumps([await probe(kind, mode, fault)
                      for kind in ("chat", "responses") for mode in ("sync", "async")
                      for fault in ("refused", "mismatch", "invalid")], indent=2))


asyncio.run(main())

"""Exercise SDK and HTTP overrides without opening a socket."""
import asyncio
import json
from pathlib import Path
import sys
import tempfile

import openai
if openai.__version__.startswith("3."):
    import httpx2 as httpx
else:
    import httpx

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from tools.examples.test_response_project_receipt import RecordedResponses, lookup


async def exercise(root, asynchronous):
    record = RecordedResponses()
    record.base_url += '/'
    record.project = 'project-A'
    record.structured()
    opts = dict(record.options, structured=True)
    attempts = []
    blocked = []

    def stop(request):
        attempts.append(request.method)
        raise AssertionError("unexpected send")

    async def rotating():
        raise AssertionError("unexpected authentication callback")

    def dynamic():
        raise AssertionError("unexpected authentication callback")

    factory = openai.AsyncOpenAI if asynchronous else openai.OpenAI
    transport = httpx.AsyncClient if asynchronous else httpx.Client
    mixed = ['aUthORIZATION', 'OpenAI-Organization', 'OpEnAI-PrOJect',
             'openai-beta', 'idempotency-key', 'Host']
    async_key = rotating if asynchronous else dynamic
    for stage in ('new', 'lost', 'local'):
        if stage == 'lost':
            record.interrupt = 'call-create'
            try:
                lookup.ResponsesReleaseLookup(root, record, **opts).start(capabilities=record.caps)
            except ConnectionResetError:
                record.interrupt = None
            else:
                raise AssertionError("missing interruption")
        if stage == 'local':
            proof = lookup.ResponsesReleaseLookup(root, record, **opts).resume(capabilities=record.caps)
            assert proof['publication_revision'] == 792
        for source in ('sdk', 'http', 'callback'):
            for name in (mixed if source != 'callback' else ['provider']):
                headers = {name: 'project-B'}
                wire = transport(transport=httpx.MockTransport(stop), trust_env=False,
                                 headers=headers if source == 'http' else {})
                try:
                    api = factory(project=record.project, base_url=record.base_url, http_client=wire,
                                  api_key=async_key if source == 'callback' else record.api_key,
                                  default_headers=headers if source == 'sdk' else {})
                    if source == 'callback':
                        # Simulate the state after a previous resolution.
                        api.api_key = record.api_key
                    job = lookup.ResponsesReleaseLookup(root, api, **opts)
                    try:
                        if asynchronous:
                            await (job.start_async if stage == 'new' else job.resume_async)(capabilities=record.caps)
                        else:
                            (job.start if stage == 'new' else job.resume)(capabilities=record.caps)
                    except ValueError as exc:
                        assert 'identity or routing header' in str(exc) or 'static SDK credential' in str(exc)
                        blocked.append([stage, source, name])
                    else:
                        raise AssertionError("unexpected local proof")
                    assert root.exists() == (stage != 'new') and not attempts
                finally:
                    if asynchronous:
                        await wire.aclose()
                    else:
                        wire.close()
    return dict(blocked=blocked, requests=len(attempts))


async def main():
    assert __debug__
    with tempfile.TemporaryDirectory(dir=ROOT/'.q4t-work') as work:
        rows = {name: await exercise(Path(work)/name, name == 'async') for name in ('sync', 'async')}
        print(json.dumps(dict(version=openai.__version__, **rows)))


if __name__ == '__main__':
    asyncio.run(main())

"""Use installed synchronous and asynchronous clients against the two sealed Matroska error records."""
import asyncio
import json
import sys
import openai


def error_result(exc, kind, status):
    assert isinstance(exc, kind) and exc.status_code == status
    return dict(status=status, exception=type(exc).__name__, code=exc.code, param=exc.param, type=exc.type)


def saved(response):
    assert response.status == "completed"
    return dict(id=response.id, colors=json.loads(response.output_text), input_tokens=response.usage.input_tokens)


def sync(record):
    with openai.OpenAI(api_key="owner", base_url=record["url"]) as owner, \
            openai.OpenAI(api_key="foreign", base_url=record["url"]) as foreign:
        bad = {}
        for label, body in record["body"].items():
            try:
                owner.responses.create(**body)
            except openai.APIStatusError as exc:
                bad[label] = error_result(exc, openai.BadRequestError, 400)
            else:
                raise AssertionError("Invalid video was accepted")
        positive = saved(owner.responses.retrieve(record["id"]))
        try:
            foreign.responses.retrieve(record["id"])
        except openai.APIStatusError as exc:
            denied = error_result(exc, openai.NotFoundError, 404)
        else:
            raise AssertionError("A different tenant could read the saved response")
    return dict(bad, stored=positive, foreign=denied)


async def asynchronous(record):
    async with openai.AsyncOpenAI(api_key="owner", base_url=record["url"]) as owner, \
            openai.AsyncOpenAI(api_key="foreign", base_url=record["url"]) as foreign:
        bad = {}
        for label, body in record["body"].items():
            try:
                await owner.responses.create(**body)
            except openai.APIStatusError as exc:
                bad[label] = error_result(exc, openai.BadRequestError, 400)
            else:
                raise AssertionError("Invalid video was accepted")
        positive = saved(await owner.responses.retrieve(record["id"]))
        try:
            await foreign.responses.retrieve(record["id"])
        except openai.APIStatusError as exc:
            denied = error_result(exc, openai.NotFoundError, 404)
        else:
            raise AssertionError("A different tenant could read the saved response")
    return dict(bad, stored=positive, foreign=denied)


if __name__ == "__main__":
    args = json.load(sys.stdin)
    print(json.dumps(dict(version=openai.__version__, roles={
        role: dict(sync=sync(row), asynchronous=asyncio.run(asynchronous(row))) for role, row in args.items()})))

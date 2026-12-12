"""Exercise an installed Assistants SDK with the native response bodies."""
import importlib
import json
from pathlib import Path
import sys

import openai

httpx = importlib.import_module(openai.DefaultHttpxClient.__mro__[1].__module__.split(".")[0])


def main(directory):
    message = json.loads((directory / "assistant-search-message.json").read_bytes())
    wire = (directory / "assistant-search.sse").read_bytes().split(b"\r\n\r\n", 1)[1]
    root = "/v1/threads/" + message["thread_id"]
    routes = []

    def transport(request):
        route = (request.method, request.url.path)
        routes.append(route)
        if route == ("POST", root + "/runs"):
            assert json.loads(request.content)["stream"] is True
            return httpx.Response(200, content=wire, headers={"content-type": "text/event-stream"})
        assert route == ("GET", root + "/messages/" + message["id"])
        return httpx.Response(200, json=message)

    class SearchEvents(openai.AssistantEventHandler):
        def on_tool_call_created(self, call):
            lifecycle.append(("created", call.type, call.id))

        def on_tool_call_done(self, call):
            lifecycle.append(("done", call.type, call.id))

        def on_run_step_done(self, step):
            if step.status == "completed" and step.step_details.type == "tool_calls":
                completed_calls.extend(call.id for call in step.step_details.tool_calls)

    lifecycle = []
    completed_calls = []
    search_deltas = []
    with httpx.Client(transport=httpx.MockTransport(transport), trust_env=False) as http:
        client = openai.OpenAI(api_key="offline", base_url="https://fixture.invalid/v1",
                               max_retries=0, http_client=http)
        events = []
        deltas = []
        with client.beta.threads.runs.stream(thread_id=message["thread_id"],
                                             assistant_id=message["assistant_id"],
                                             event_handler=SearchEvents()) as stream:
            for event in stream:
                events.append(event.event)
                if event.event == "thread.run.step.delta":
                    for call in event.data.delta.step_details.tool_calls:
                        assert call.type == "file_search" and call.index == 0 and call.file_search == {}
                        search_deltas.append(call.id)
                if event.event == "thread.message.delta":
                    for part in event.data.delta.content:
                        for ref in part.text.annotations or []:
                            deltas.append(ref.model_dump(exclude_none=True))
            final, = stream.get_final_messages()
        stored = client.beta.threads.messages.retrieve(message["id"], thread_id=message["thread_id"])
        search, = search_deltas
        # These pinned handlers retain the current call across the tool step,
        # following message step and run terminal. Only the tool step settled it.
        assert lifecycle == [("created", "file_search", search)] + [("done", "file_search", search)] * 3
        assert completed_calls == [search]
        assert len(routes) == 2 and events[-1] == "thread.run.completed"
        assert final.id == stored.id == message["id"]
        assert final.content[0].text.model_dump() == stored.content[0].text.model_dump()
        text = stored.content[0].text
        ref, = text.annotations
        assert ref.text == "[file:" + ref.file_citation.file_id + "]"
        assert text.value[ref.start_index:ref.end_index] == ref.text
        assert deltas == [dict(ref.model_dump(exclude_none=True), index=0)]
        print(json.dumps(dict(version=openai.__version__, frames=len(events), file=ref.file_citation.file_id,
                              start=ref.start_index, end=ref.end_index, annotation_deltas=len(deltas),
                              search=search, completed_tool_steps=len(completed_calls),
                              tool_callbacks=[name for name, _, _ in lifecycle])))


if __name__ == "__main__":
    main(Path(sys.argv[1]))

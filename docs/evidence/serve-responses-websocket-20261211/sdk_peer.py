"""Consume a recorded tool turn and prewarm with the installed official SDK."""
import json
import sys

import openai


def main(config):
    events = []
    typed_steer = False
    with openai.OpenAI(api_key="fixture", base_url=config["base"],
                       max_retries=0, timeout=10) as client:
        has_transport = hasattr(client.responses, "connect")
        if has_transport:
            options = dict(open_timeout=5, close_timeout=2, proxy=None)
            with client.responses.connect(max_retries=0, websocket_connection_options=options) as link:
                typed_steer = hasattr(link.response, "steer")
                for case in config["cases"]:
                    lane = case["lane"]
                    link.send(dict(type="response.create", model="fixture", stream_id=lane,
                                   input="Read the test record."))
                    for index in range(case["count"]):
                        event = link.recv().model_dump(mode="json", by_alias=True, exclude_none=True)
                        events.append(event)
                        if index == 0 and case["steer"]:
                            steer = dict(previous_response_id=event["response"]["id"],
                                         input="Return the supplied record.")
                            if typed_steer:
                                link.response.steer(**steer)
                            else:
                                link.send(dict(type="response.steer", **steer))
                        if event["type"] == "response.steer.pending":
                            call, = event["required_input"]
                            result = dict(type="function_call_output", call_id=call["call_id"],
                                          output=config["answer"])
                            link.send(dict(type="response.create", model="fixture", stream_id=lane,
                                           previous_response_id=event["steer"]["previous_response_id"],
                                           input=[result]))
    print(json.dumps(dict(version=openai.__version__, transport=has_transport,
                          typed_steer=typed_steer, events=events)))


if __name__ == "__main__":
    main(json.load(sys.stdin))

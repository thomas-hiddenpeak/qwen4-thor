"""Offline client contracts; no network, tokenizer, model, or GPU dependencies."""
from copy import deepcopy
from dataclasses import asdict
from decimal import Decimal
from email.message import Message
import gzip
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch
import urllib.error

import agent_tools_demo as demo
import chat_client as client
from test_deadline_http import DeadlineTests


WAV = "UklGRjgAAABXQVZFZm10IBAAAAABAAEAgD4AAIA+AAABAAgAZGF0YRQAAACAgICAgICAgICAgICAgICAgICAgA=="
MP3_HEADER = "//OYxAAhgG6oP08A"
USAGE = dict(prompt_tokens=10, completion_tokens=4, total_tokens=14,
             prompt_tokens_details=dict(cached_tokens=3))
LOOKUP_TOOLS = [dict(type="function", function=dict(name="lookup"))]
CALL = dict(id="call-0", type="function", function=dict(
    name="lookup", arguments='{"key":"audit"}'))
MESSAGE = dict(role="assistant", content=None, reasoning_content="思考\n",
               tool_calls=[CALL])


def frame(event):
    return b"data: " + json.dumps(event, ensure_ascii=False).encode() + b"\r\n\r\n"


def chunk(delta, finish=None, identifier="request-1"):
    return dict(id=identifier, model="qwen3.8-flash-next",
        object="chat.completion.chunk", choices=[dict(index=0, delta=delta,
                                                      finish_reason=finish)])


def stream(deltas=(), *, finish="tool_calls", identifier="request-1"):
    events = [chunk({"role": "assistant", "content": ""}, identifier=identifier)]
    events.extend(chunk(d, identifier=identifier) for d in deltas)
    events.append(chunk({}, finish, identifier))
    events.append(dict(id=identifier, model="qwen3.8-flash-next",
        object="chat.completion.chunk", choices=[], usage=deepcopy(USAGE)))
    return b"".join(frame(e) for e in events) + b"data: [DONE]\r\n\r\n"


def tool_deltas():
    return [{"reasoning_content": "思考\n"},
            {"tool_calls": [dict(index=0, **deepcopy(CALL))]}]


def whole(message=MESSAGE, finish="tool_calls", identifier="request-1"):
    return dict(id=identifier, model="qwen3.8-flash-next",
        object="chat.completion", choices=[dict(index=0,
        message=deepcopy(message), finish_reason=finish)], usage=deepcopy(USAGE))


def completion(message=MESSAGE, finish="tool_calls", identifier="request-1"):
    return client.read_json(io.BytesIO(json.dumps(
        whole(message, finish, identifier), ensure_ascii=False).encode()))


def capabilities():
    return dict(object="q4t.capabilities", schema_version=1,
        model="qwen3.8-flash-next", protocol_source_sha256="a" * 64,
        chat=dict(messages=True, reasoning_content=True, tool_calls=True,
                  stream=True, stream_include_usage=True),
        tools=dict(type="function", execution="client", tool_choice=["auto"],
                   parallel_tool_calls=[True]),
        template=dict(id="qwen4_exp-native-v1", reference_sha256="b" * 64,
                      renderer_source_sha256="c" * 64,
                      tool_history_source_sha256="d" * 64,
                      fixture_sha256="e" * 64))


class Response(io.BytesIO):
    def __init__(self, data, mime="text/event-stream", status=200):
        super().__init__(data)
        self.status = status
        self.headers = Message()
        self.headers["Content-Type"] = mime


class StoredChatRecovery(unittest.TestCase):
    @staticmethod
    def capture():
        path = (Path(__file__).resolve().parents[2] / "docs/evidence" /
                "serve-chat-mixed-history-20261212/http.json.gz")
        rows = json.loads(gzip.decompress(path.read_bytes()))
        return (rows[3]["path"].split("/")[4], [json.loads(r["body"]) for r in rows[3:5]],
                rows[1]["request"]["messages"])

    def test_history_matches_original_prompt_and_tool_result(self):
        cid, pages, source = self.capture()
        untouched = deepcopy(pages)
        history = client.restore_stored_messages(cid, pages, expected_count=6)
        self.assertEqual(history, source)
        self.assertEqual(client.make_request(history, [])["messages"], source)
        history[3]["tool_calls"][0]["id"] = "edited"
        self.assertEqual(pages, untouched)

    def test_read_keeps_the_original_endpoint_key_and_opener_across_a_turn(self):
        cid, pages, original = self.capture()
        api = client.ChatClient("https://q4t.invalid/one/v1", api_key="first")
        replies = iter([whole(identifier=cid), *pages])
        sent = []

        def get(request, timeout):
            sent.append((request.full_url, request.get_header("Authorization")))
            api.api_key = "second"
            api.base = "https://q4t.invalid/two/v1"
            api.opener = None
            response = Response(json.dumps(next(replies)).encode(), "application/json")
            response.headers["X-Q4T-Chat-History"] = "a" * 32
            return response

        body = dict(model="qwen3.8-flash-next", store=True, request_id=cid,
                    messages=original, tools=deepcopy(LOOKUP_TOOLS))
        with patch.object(api.opener, "open", side_effect=get):
            self.assertEqual(api.stored_turn(cid, body)["messages"], original)
        self.assertEqual(len(sent), 3)
        for url, key in sent:
            self.assertTrue(url.startswith("https://q4t.invalid/one/v1/"))
            self.assertEqual(key, "Bearer first")
        self.assertEqual(api.api_key, "second")
        self.assertIsNone(api.opener)

    def test_changed_opener_headers_stop_before_the_second_message_page(self):
        cid, pages, _ = self.capture()
        api = client.ChatClient("https://q4t.invalid/v1")

        def get(request, timeout):
            api.opener.addheaders.append(("X-Scope", "second"))
            return Response(json.dumps(pages[0]).encode(), "application/json")

        with patch.object(api.opener, "open", side_effect=get) as send:
            with self.assertRaisesRegex(client.ProtocolError, "opener headers changed"):
                api.stored_messages(cid)
        send.assert_called_once()

    def test_citation_history_and_generated_output_have_separate_budgets(self):
        cid, pages, source = self.capture()
        ref = dict(type="url_citation", url_citation=dict(
            url="x:doc", title="", start_index=0, end_index=1))
        refs = [ref] * 4097
        pages[0]["data"][1]["annotations"] = refs
        source[1]["annotations"] = refs
        restored = client.restore_stored_messages(cid, pages)
        self.assertEqual(restored, source)
        body = client.make_request(restored, [], json_schema=dict(type="object"))
        self.assertEqual(json.loads(client.dump_json(body))["messages"][:-1], source[:-1])
        self.assertTrue(body["messages"][-1]["content"].startswith(source[-1]["content"]))
        refs[-1] = dict(ref, url_citation=dict(ref["url_citation"], url="relative"))
        for check in (lambda: client.restore_stored_messages(cid, pages),
                      lambda: client.make_request(source, [])):
            with self.assertRaisesRegex(client.ProtocolError, "citation URI"):
                check()
        refs[-1] = ref
        for n in (4096, 4097):
            msg = dict(role="assistant", content="答", annotations=refs[:n])
            raw = stream([dict(content="答", annotations=refs[:4096]),
                          dict(annotations=refs[4096:n])], finish="stop")
            for read in (lambda: completion(msg, "stop"),
                         lambda: client.read_sse(io.BytesIO(raw))):
                if n == 4096:
                    self.assertEqual(read().message["annotations"], refs[:n])
                else:
                    with self.assertRaisesRegex(client.ProtocolError, "annotation"):
                        read()

    def test_stored_turn_binds_detail_before_first_page(self):
        from urllib.parse import parse_qs, urlsplit

        cid, pages, original = self.capture()
        body = dict(model="qwen3.8-flash-next", store=True, request_id=cid,
                    tools=deepcopy(LOOKUP_TOOLS))
        agent = client.ChatClient("https://q4t.invalid/v1")
        tag, other = "0" * 32, "1" * 32
        for expected, tags, calls in [
                (None, [tag, tag, tag], 3), (tag, [tag, tag, tag], 3),
                (None, [None], 1), (tag, [other], 1), (None, [tag, None], 2),
                (None, [tag, other], 2), (tag, [tag, tag, other], 3)]:
            replies = []
            for value, header in zip([whole(identifier=cid), *pages], tags):
                response = Response(json.dumps(value).encode(), "application/json")
                if header is not None:
                    response.headers["X-Q4T-Chat-History"] = header
                replies.append(response)
            with self.subTest(tags=tags, expected=expected), patch.object(agent, "_open", side_effect=replies) as send:
                request = body if expected else dict(body, messages=original)
                if tags == [tag, tag, tag]:
                    turn = agent.stored_turn(cid, request, expected_history_id=expected)
                    self.assertEqual(turn["completion"].message, MESSAGE)
                    self.assertEqual(turn["messages"], original)
                    self.assertEqual(turn["history_id"], tag)
                else:
                    with self.assertRaises(client.ProtocolError):
                        agent.stored_turn(cid, request, expected_history_id=expected)
                self.assertEqual(send.call_count, calls)
                for i, call in enumerate(send.call_args_list):
                    request = call.args[0]
                    self.assertEqual(request.get_method(), "GET")
                    query = parse_qs(urlsplit(request.full_url).query)
                    self.assertEqual(query.get("q4t_history_id"), [tag] if expected or i else None)
        with patch.object(agent, "_open") as send:
            with self.assertRaisesRegex(client.ProtocolError, "original input or history ID"):
                agent.stored_turn(cid, body, expected_count=len(original))
            for options in (dict(expected_history_id="bad"), dict(page_size=0),
                            dict(expected_count=True), dict(shrink_on_pressure=1)):
                with self.assertRaises(client.ProtocolError):
                    agent.stored_turn(cid, body, **options)
            send.assert_not_called()

    def test_missing_input_content_is_not_an_explicit_null_result(self):
        api = client.ChatClient("https://q4t.invalid/v1")
        legacy = dict(role="assistant", function_call=dict(name="read", arguments="{}"))
        bodies = [[dict(role="assistant", **fields)] for fields in (
            {}, dict(reasoning="r"), dict(reasoning_content="r", refusal=None),
            dict(tool_calls=[], audio=None, function_call=None), dict(tool_calls=None))]
        bodies.append([legacy, dict(role="function", name="read")])
        with patch.object(api, "_open") as send:
            for messages in bodies:
                source = deepcopy(messages)
                request = dict(store=True, model="qwen3.8-flash-next", messages=messages)
                with self.subTest(messages=messages), self.assertRaisesRegex(
                        client.ProtocolError, "missing stored Chat input content"):
                    api.stored_turn("chat-1", request, expected_history_id="a"*32)
                self.assertEqual(messages, source)
                messages[-1]["content"] = None
                self.assertEqual(client._stored_turn_inputs(request, None)[-1]["content"], None)
            for role in ("user", "system", "developer", "tool"):
                for message in (dict(role=role), dict(role=role, content=None)):
                    with self.assertRaisesRegex(client.ProtocolError, "input content"):
                        api.stored_turn("chat-1", dict(request, messages=[message]))
            send.assert_not_called()

    def test_assistant_payload_allows_omitting_content_on_recovery(self):
        for fields in (dict(refusal=""), dict(refusal="declined"), dict(audio=dict(id="audio_r")),
                       dict(tool_calls=[CALL]), dict(tool_calls=[CALL["function"]]),
                       dict(function_call=CALL["function"], tool_calls=[])):
            source = dict(role="assistant", **fields)
            projected, = client._stored_turn_inputs(dict(messages=[source]), 1)
            self.assertIsNone(projected["content"])
            self.assertNotIn("content", source)

    def test_stored_turn_checks_the_original_input_before_returning_tools(self):
        cid, pages, original = self.capture()
        agent = client.ChatClient("https://q4t.invalid/v1")
        body = dict(model="qwen3.8-flash-next", store=True, request_id=cid,
                    tools=deepcopy(LOOKUP_TOOLS))
        first = pages[0]["data"][0]
        prompt = first["content"]
        single = dict(pages[0], data=[first], last_id=first["id"], has_more=False)

        def read(source, inputs, mutate=None, **options):
            request = dict(body, **inputs)
            detail = whole(identifier=cid)
            if "prompt" in inputs:
                del request["tools"]
                detail = whole(dict(role="assistant", content="raw"), "stop", cid)
            calls = iter([detail, *source])

            def open_response(*_args):
                if mutate:
                    mutate()
                response = Response(client.dump_json(next(calls)).encode(), "application/json")
                response.headers["X-Q4T-Chat-History"] = "a" * 32
                return response

            with patch.object(agent, "_open", side_effect=open_response):
                return agent.stored_turn(cid, request, **options)

        self.assertEqual(read([single], dict(prompt=prompt))["messages"], original[:1])
        with self.assertRaisesRegex(client.ProtocolError, "input mismatch"):
            read([single], dict(prompt="wrong"))
        with patch.object(agent, "_open") as send:
            for fields in (dict(messages=original, prompt="q"), dict(prompt=None),
                           dict(messages=None), dict(messages=[]), dict(messages=[None])):
                with self.assertRaises(client.ProtocolError):
                    agent.stored_turn(cid, dict(body, **fields))
            with self.assertRaises(client.ProtocolError):
                agent.stored_turn(cid, dict(body, messages=original), expected_count=1)
            send.assert_not_called()

        source = deepcopy(original)
        source[0]["name"] = source[1]["refusal"] = None
        del source[3]["content"]
        saved = deepcopy(source)
        self.assertEqual(read(pages, dict(messages=source))["messages"], original)
        self.assertEqual(source, saved)
        for fields in (dict(tool_calls=None), dict(reasoning="R", reasoning_content=None),
                       dict(reasoning_content="R", reasoning=None)):
            wire = deepcopy(pages)
            wire[0]["data"][1].update(fields)
            exact = deepcopy(original)
            exact[1].update(fields)
            normalized = deepcopy(exact)
            normalized[1] = {k: v for k, v in exact[1].items() if v is not None}
            self.assertEqual(read(wire, dict(messages=exact))["messages"], normalized)
            with self.assertRaisesRegex(client.ProtocolError, "input mismatch"):
                read(wire, dict(messages=normalized))
            with self.assertRaisesRegex(client.ProtocolError, "input mismatch"):
                read(pages, dict(messages=exact))
        full = dict(id="audio_example", expires_at=42, data="AQ==", transcript="hi")
        with patch.object(agent, "_open") as send:
            with self.assertRaisesRegex(client.ProtocolError, "audio reference"):
                agent.stored_turn(cid, dict(body, messages=[dict(role="assistant", audio=full)]))
            send.assert_not_called()
        source[4]["content"] = "different result"
        with self.assertRaisesRegex(client.ProtocolError, "input mismatch"):
            read(pages, dict(messages=source), lambda: source[4].update(original[4]))
        with self.assertRaisesRegex(client.ProtocolError, "incomplete"):
            read([single], dict(messages=original))

        args = {"n": 9007199254740993, "flag": True, "d": Decimal("0.30000000000000001")}
        pages[1]["data"][1]["tool_calls"][0]["function"]["arguments"] = args
        fn = source[3]["tool_calls"][0]["function"]
        fn["arguments"] = dict(reversed(list(args.items())))
        read(pages, dict(messages=source))
        for change in (dict(n=9007199254740992), dict(flag=1), dict(d=0.3)):
            fn["arguments"] = dict(args, **change)
            with self.assertRaisesRegex(client.ProtocolError, "input mismatch"):
                read(pages, dict(messages=source))

    def test_stored_history_is_bound_before_exposing_a_tool_turn(self):
        cid, pages, original = self.capture()
        agent = client.ChatClient("https://q4t.invalid/v1")
        token = "a" * 32
        for first, last, strict, ok in [
                ([token], [token], True, True), ([], [], False, True), ([], [], True, False),
                ([token], ["b" * 32], False, False), ([token], [], False, False),
                ([], [token], False, False), ([token], [token, token], False, False),
                (["A" * 32], [], False, False), ([""], [], False, False)]:
            replies = [Response(json.dumps(page).encode(), "application/json") for page in pages]
            for response, values in zip(replies, [first, last]):
                for value in values:
                    response.headers["X-Q4T-Chat-History"] = value
            with self.subTest(first=first, last=last, strict=strict), \
                    patch.object(agent, "_open", side_effect=replies):
                if ok:
                    self.assertEqual(agent.stored_messages(cid, require_history_id=strict), original)
                else:
                    with self.assertRaisesRegex(client.ProtocolError, "stored Chat history"):
                        agent.stored_messages(cid, require_history_id=strict)

    def test_shrink_only_the_refused_message_get_with_one_deadline(self):
        cid, pages, original = self.capture()
        agent = client.ChatClient("https://q4t.invalid/v1", timeout=10)
        rows = pages[0]["data"] + pages[1]["data"]
        limits = []
        denied = b'{"error":{"code":"chat_page_memory_exhausted"}}'

        def send(request, timeout):
            self.assertEqual(request.method, "GET")
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(request.full_url).query)
            limits.append((int(query["limit"][0]), query.get("after", [None])[0]))
            if len(limits) == 2:
                raise urllib.error.HTTPError(request.full_url, 503, "busy",
                                             Response(b"", "application/json").headers, io.BytesIO(denied))
            part = rows[:4] if len(limits) == 1 else [rows[len(limits)+1]]
            return Response(json.dumps(dict(object="list", data=part, first_id=part[0]["id"],
                                            last_id=part[-1]["id"], has_more=len(limits) < 4)).encode(),
                            "application/json")

        with patch.object(agent.opener, "open", side_effect=send):
            self.assertEqual(agent.stored_messages(cid, page_size=4, expected_count=6,
                                                   shrink_on_pressure=True), original)
        self.assertEqual(limits, [(4, None), (4, rows[3]["id"]), (1, rows[3]["id"]), (1, rows[4]["id"])])
        with patch.object(agent, "_open", side_effect=client.RemoteError(
                503, denied, headers=Response(b"", "application/json").headers)) as get, \
                patch.object(client.time, "monotonic", side_effect=[100, 101, 111]):
            with self.assertRaises(TimeoutError):
                agent.stored_messages(cid, shrink_on_pressure=True)
        self.assertEqual(get.call_count, 1)

    def test_stored_argument_limits_keep_identified_errors_only(self):
        cid, pages, _ = self.capture()
        ids = [row["id"] for row in pages[0]["data"]]
        raw = '{"x":' + '[' * 64 + ']' * 64 + '}'
        fn = dict(name="lookup", arguments=raw)

        def restore(call, **link):
            messages = [dict(role="assistant", content=None, tool_calls=[call]),
                        dict(role="tool", content="rejected", **link)]
            split = [dict(object="list", first_id=key, last_id=key, has_more=i == 0,
                          data=[dict(msg, id=key, content_parts=None)])
                     for i, (msg, key) in enumerate(zip(messages, ids, strict=True))]
            self.assertEqual(client.restore_stored_messages(cid, split), messages)

        restore(dict(type="function", id="a", function=fn), tool_call_id="a")
        for call in (fn, dict(type="function", function=fn)):
            with self.assertRaises(client.ProtocolError):
                restore(call)

    def test_stored_media_checks_sources_and_cache_markers_before_replay(self):
        cid, pages, _ = self.capture()
        item = pages[0]["first_id"]

        def restore(part):
            row = dict(role="user", id=item, content=None, content_parts=[part])
            page = dict(object="list", first_id=item, last_id=item, data=[row], has_more=False)
            self.assertEqual(client.restore_stored_messages(cid, [page]),
                             [dict(role="user", content=[part])])

        marker = dict(mode="explicit", ttl="12h")
        audio = dict(type="input_audio", input_audio=dict(data=WAV, format="wav"))
        restore(dict(audio, prompt_cache_breakpoint=marker))
        prefix = b"ID3\x04\0\x10\0\0\0\1X3DI\x04\0\x10\0\0\0\1"
        mpeg = client.base64.b64decode(MP3_HEADER)

        def replay(raw):
            part = dict(format="mp3", data=client.base64.b64encode(raw).decode())
            restore(dict(type="input_audio", input_audio=part))

        replay(prefix + mpeg)
        for raw in (prefix, prefix + b"fLaCabcdefghijk", prefix + b"\xff\xf1abcdefghijk",
                    prefix[:-1] + b"0" + mpeg, b"ID3" + bytes(9)):
            with self.assertRaises(client.ProtocolError):
                replay(raw)
        restore(dict(type="file", file=dict(file_id="f-1", filename="资料.pdf")))
        restore(dict(type="file", file=dict(file_data="data:application/pdf;base64,AAA=")))
        for value in ({}, dict(file_id="f", file_data="AQ=="), dict(file_id="f", filename="中"*342),
                      dict(file_id="f/1"), dict(file_data="AAB="), dict(file_data="data:x,AQ=="),
                      dict(file_data="data:application/pdf;base64,"),
                      dict(filename="a.pdf", file_data="UEsDBA==")):
            with self.assertRaises(client.ProtocolError):
                restore(dict(type="file", file=value))
        for data in (dict(format="ogg", data=WAV), dict(format="mp3", data="AB=="),
                     dict(format="wav", data=WAV, extra=None), dict(format="wav", data="AQ=="),
                     dict(format="wav", data=MP3_HEADER), dict(format="mp3", data=WAV),
                     dict(format="wav", data=WAV[:-4]), dict(format="mp3", data="//EAAAAAAAAAAAAA")):
            with self.assertRaises(client.ProtocolError):
                restore(dict(type="input_audio", input_audio=data))
        for bad in (None, {}, dict(marker, ttl=None), dict(marker, mode="implicit")):
            with self.assertRaises(client.ProtocolError):
                restore(dict(audio, prompt_cache_breakpoint=bad))

    def test_stored_files_and_explicit_images_share_slots_across_pages(self):
        cid, pages, _ = self.capture()
        file = dict(type="file", file=dict(file_data="JVBERi0="))
        image = dict(type="image_url", image_url=dict(url="https://example.invalid/image.png"))
        rows = [row for page in pages for row in page["data"]]
        for row in rows:
            key = row["id"]
            row.clear()
            row.update(id=key, role="user", content=None, content_parts=[file])
        rows[0]["content_parts"] *= 32 - len(rows)
        rows[-1]["content_parts"].append(image)
        self.assertEqual(len(client.restore_stored_messages(cid, pages)), len(rows))
        rows[-1]["content_parts"].append(file)
        with self.assertRaisesRegex(client.ProtocolError, "too many stored file sources"):
            client.restore_stored_messages(cid, pages)

    def test_visual_limit_counts_sources_across_pages_not_projected_frames(self):
        cid, pages, _ = self.capture()
        url = "data:image/png;base64,AQ=="
        image = dict(type="image_url", image_url=dict(url=url))
        audio = dict(type="input_audio", input_audio=dict(data=MP3_HEADER, format="mp3"))
        for page in pages:
            page["data"] = [dict(id=row["id"], role="user", content=None,
                                 content_parts=[image, audio]) for row in page["data"]]
        last = pages[-1]["data"][-1]
        clip = dict(video_frames=[url] * 32)
        last["original_content_parts"] = [image, audio, image, clip]
        last["content_parts"] += [image] * 33
        history = client.restore_stored_messages(cid, pages)
        self.assertEqual(history[-1]["content"], last["original_content_parts"])
        last["original_content_parts"].append(image)
        last["content_parts"].append(image)
        with self.assertRaisesRegex(client.ProtocolError, "too many stored visual items"):
            client.restore_stored_messages(cid, pages)

    def test_stored_video_keeps_exact_times_and_checks_raw_frames(self):
        cid, pages, _ = self.capture()
        item = pages[0]["first_id"]
        still = dict(type="image_url", image_url=dict(url="YQ=="))
        clip = dict(video_frames=["YQ==", "YQ=="])
        row = dict(id=item, role="user", content=None, content_parts=[still, still],
                   original_content_parts=[clip])
        page = dict(object="list", first_id=item, last_id=item, data=[row], has_more=False)
        for times in ([Decimal("5e-324"), 86400], [0, Decimal("86399.999999999999")]):
            clip["video_timestamps"] = times
            self.assertEqual(client.restore_stored_messages(cid, [page])[0]["content"], [clip])
        for times in ([0, Decimal("86400.000000000001")], [Decimal("1e-600"), 1],
                      [Decimal("-1e-600"), 1], [1, Decimal("1.00000000000000001")]):
            clip["video_timestamps"] = times
            with self.assertRaises(client.ProtocolError):
                client.restore_stored_messages(cid, [page])
        del clip["video_timestamps"]
        raw = "UklGRg=="
        webp = dict(type="image_url", image_url=dict(url="data:image/webp;base64," + raw))
        clip["video_frames"][1] = raw
        row["content_parts"][1] = webp
        with self.assertRaises(client.ProtocolError):
            client.restore_stored_messages(cid, [page])
        row.update(original_content_parts=[dict(image_url=raw)], content_parts=[webp])
        self.assertEqual(client.restore_stored_messages(cid, [page])[0]["content"], [dict(image_url=raw)])

    def test_stored_image_source_and_frame_transport(self):
        cid, pages, _ = self.capture()
        item = pages[0]["first_id"]

        def restore(url, frame=False):
            part = dict(type="image_url", image_url=dict(url=url))
            row = dict(id=item, role="user", content=None, content_parts=[part])
            if frame:
                row.update(original_content_parts=[dict(video_frames=[url, url])], content_parts=[part, part])
            page = dict(object="list", first_id=item, last_id=item, data=[row], has_more=False)
            return client.restore_stored_messages(cid, [page])

        limit = "https://a/" + "界"*2727 + "z"
        for url in ("https://example.invalid/a@b", limit, "data:image/webp;base64,AA=="):
            self.assertEqual(restore(url)[0]["content"][0]["image_url"]["url"], url)
            with self.assertRaises(client.ProtocolError):
                restore(url, frame=True)
        for url in ("https://user@host", "https:///empty", "http://host/a b", "http://host/a\\b",
                    limit + "z", "data:image/png;base64,", "data:image/png;base64,AB==",
                    "data:image/svg+xml;base64,AA==", "AAB=", "file:///bad"):
            with self.assertRaises(client.ProtocolError):
                restore(url)

    def test_offline_history_restores_the_measured_page(self):
        class RefreshingRows(list):
            reads = 0

            def __iter__(self):
                self.reads += 1
                return super().__iter__() if self.reads == 1 else iter(refresh)

        cid, pages, source = self.capture()
        refresh = deepcopy(pages[1]["data"])
        refresh[2]["content"] = "later"
        rows = RefreshingRows(pages[1]["data"])
        pages[1]["data"] = rows
        self.assertEqual(client.restore_stored_messages(cid, pages), source)
        self.assertEqual(rows.reads, 1)
        rows.reads = 0
        rows[2]["tool_call_id"] = "wrong"
        with self.assertRaises(client.ProtocolError):
            client.restore_stored_messages(cid, pages)
        self.assertEqual(rows.reads, 1)
        cycle = []
        cycle.append(cycle)
        pages[1]["data"] = cycle
        with self.assertRaisesRegex(client.ProtocolError, "complexity"):
            client.restore_stored_messages(cid, pages)

    def test_offline_page_read_errors_remain_protocol_errors(self):
        cid, pages, _ = self.capture()

        class BrokenRows(list):
            reads = 0

            def __iter__(self):
                self.reads += 1
                raise problem

        for problem in (json.JSONDecodeError("incomplete", "[", 1),
                        OverflowError("range"), RecursionError("depth"),
                        client.ProtocolError("invalid page")):
            with self.subTest(error=type(problem).__name__):
                rows = BrokenRows()
                pages[1]["data"] = rows
                with self.assertRaises(client.ProtocolError) as failure:
                    client.restore_stored_messages(cid, pages)
                self.assertEqual(rows.reads, 1)
                if isinstance(problem, client.ProtocolError):
                    self.assertIs(failure.exception, problem)
                else:
                    self.assertIs(failure.exception.__cause__, problem)

    def test_audio_limit_spans_stored_pages(self):
        cid, pages, _ = self.capture()
        audio = dict(type="input_audio", input_audio=dict(data=MP3_HEADER, format="mp3"))
        for page in pages:
            for row in page["data"]:
                key = row["id"]
                row.clear()
                row.update(id=key, role="user", content=None, content_parts=[audio])
        last = pages[-1]["data"][-1]["content_parts"]
        last.extend([audio, audio])
        self.assertEqual(len(client.restore_stored_messages(cid, pages)), 6)
        last.append(audio)
        with self.assertRaises(client.ProtocolError):
            client.restore_stored_messages(cid, pages)

    def test_cursor_positions_tail_and_tool_association(self):
        cid, pages, _ = self.capture()
        for modified in ([], pages[:1], pages[::-1], pages + pages, [pages[0], *pages],
                         [dict(pages[0], last_id="other"), pages[1]]):
            with self.assertRaises(client.ProtocolError):
                client.restore_stored_messages(cid, modified)
        with self.assertRaises(client.ProtocolError):
            client.restore_stored_messages("another", pages)
        with self.assertRaises(client.ProtocolError):
            client.restore_stored_messages(cid, [dict(pages[0], has_more=False)], expected_count=6)
        for page, index, edit in [(1, 2, dict(tool_call_id="foreign")),
                                  (0, 1, dict(content="different")), (1, 0, dict(role="tool", name=1)),
                                  (0, 1, dict(reasoning="x", reasoning_content="y"))]:
            changed = deepcopy(pages)
            changed[page]["data"][index].update(edit)
            with self.assertRaises(client.ProtocolError):
                client.restore_stored_messages(cid, changed)

    def test_two_gets_one_deadline_and_cumulative_budget(self):
        cid, pages, original = self.capture()
        agent = client.ChatClient("https://q4t.invalid/api/v1", api_key="fixture", timeout=10)
        raw = [json.dumps(p).encode() for p in pages]
        def replies():
            return [Response(body, "application/json") for body in raw]
        with patch.object(agent, "_open", side_effect=replies()) as get, \
                patch.object(client.time, "monotonic", side_effect=[100, 101, 104]):
            self.assertEqual(agent.stored_messages(cid, page_size=7), original)
        self.assertEqual([c.args[1] for c in get.call_args_list], [9, 6])
        for i, call in enumerate(get.call_args_list):
            req = call.args[0]
            self.assertEqual(req.method, "GET")
            self.assertEqual(req.get_header("Authorization"), "Bearer fixture")
            path = f"https://q4t.invalid/api/v1/chat/completions/{cid}/messages?order=asc&limit=7"
            self.assertEqual(req.full_url, path + ("&after=" + pages[0]["last_id"] if i else ""))
        with patch.object(agent, "_open", side_effect=replies()) as get, \
                patch.object(client.time, "monotonic", side_effect=[100, 101, 111]):
            with self.assertRaises(TimeoutError):
                agent.stored_messages(cid)
            get.assert_called_once()
        with patch.object(agent, "_open", side_effect=replies()), \
                patch.object(client, "MAX_RESPONSE_BYTES", sum(map(len, raw)) - 1):
            with self.assertRaises(client.ProtocolError):
                agent.stored_messages(cid)

    def test_invalid_get_and_failed_page_never_return_partial_history(self):
        cid, pages, _ = self.capture()
        agent = client.ChatClient("https://q4t.invalid/v1")
        with patch.object(agent, "_open") as get:
            for bad, opts in (("../q", {}), (cid, {"page_size": True}), (cid, {"expected_count": 4097})):
                with self.assertRaises(client.ProtocolError):
                    agent.stored_messages(bad, **opts)
            get.assert_not_called()
        body = json.dumps(pages[0]).encode()
        for reply in (Response(body, status=200), Response(body, "application/json", 201),
                      Response(b'{"has_more":false,' + body[1:], "application/json")):
            with patch.object(agent, "_open", return_value=reply) as get:
                with self.assertRaises(client.ProtocolError):
                    agent.stored_messages(cid)
                get.assert_called_once()
        with patch.object(agent, "_open", side_effect=[
                Response(body, "application/json"), client.RemoteError(404, "gone")]) as get:
            with self.assertRaises(client.RemoteError):
                agent.stored_messages(cid)
            self.assertEqual(get.call_count, 2)


class ClientContracts(unittest.TestCase):
    @staticmethod
    def creation_options():
        caps = capabilities()
        caps["application_state"] = dict(stored_chat_creation_receipt=dict(
            header="Idempotency-Key", requires_store=True, claim_before_preparation=True,
            lookup_field="q4t_replay_only", lookup_value=True, retention_seconds=86400,
            replay="stored_completion", stream="reconstructed_deltas",
            missing_receipt="stored_write_outcome_unknown"))
        return dict(key="!" + "~" * 254, capabilities=caps)

    def test_stored_chat_create_and_recover_only_use_one_post_each(self):
        api = client.ChatClient("https://q4t.invalid/v1", api_key="fixture")
        api.opener = MagicMock()
        for use_stream in (False, True):
            body = dict(model="qwen3.8-flash-next", store=True, stream=use_stream,
                        messages=[dict(role="user", content="q")], tools=deepcopy(LOOKUP_TOOLS),
                        request_id="request-1", cancel_token="a"*64)
            original = deepcopy(body)
            for lookup in (False, True):
                api.opener.reset_mock()
                api.opener.open.return_value = (Response(stream(tool_deltas())) if use_stream else
                    Response(json.dumps(whole()).encode(), "application/json"))
                options = self.creation_options()
                if lookup:
                    answer = api.recover_stored_completion(body, completion_id="request-1", **options)
                else:
                    answer = api.create_stored_completion(body, **options)
                self.assertEqual(answer.message["tool_calls"], [CALL])
                api.opener.open.assert_called_once()
                sent = api.opener.open.call_args.args[0]
                self.assertEqual(sent.full_url, "https://q4t.invalid/v1/chat/completions")
                self.assertEqual(sent.get_method(), "POST")
                self.assertEqual(sent.get_header("Idempotency-key"), options["key"])
                self.assertEqual(json.loads(sent.data),
                                 dict(original, q4t_replay_only=True) if lookup else original)
                self.assertEqual(body, original)

    def test_chat_framing_does_not_depend_on_history_selection(self):
        api = client.ChatClient("https://q4t.invalid/v1")
        api.opener = MagicMock()
        for stream_mode in (False, True):
            body = dict(model="qwen3.8-flash-next", store=True, stream=stream_mode,
                        messages=[dict(role="user", content="q")], tools=deepcopy(LOOKUP_TOOLS),
                        request_id="request-1", cancel_token="a"*64)
            wire = stream(tool_deltas()) if stream_mode else json.dumps(whole()).encode()
            for delta in (-1, 0, 1):
                for method in (api.complete, api.create_stored_completion, api.recover_stored_completion,
                               *(() if stream_mode else (api.stored_completion,))):
                    api.opener.reset_mock()
                    response = Response(wire, "text/event-stream" if stream_mode else "application/json")
                    response.headers["Content-Length"] = str(len(wire)+delta)
                    api.opener.open.return_value = response
                    args = ("request-1", body) if method == api.stored_completion else (body,)
                    options = self.creation_options() if method in (
                        api.create_stored_completion, api.recover_stored_completion) else {}
                    if delta:
                        with self.assertRaisesRegex(client.ProtocolError, "response length"):
                            method(*args, **options)
                    else:
                        self.assertEqual(method(*args, **options).message["tool_calls"], [CALL])
                    api.opener.open.assert_called_once()

    def test_creation_history_requires_one_header_and_a_complete_answer(self):
        tag = "ab" * 16
        api = client.ChatClient("https://q4t.invalid/v1")
        api.opener = MagicMock()
        for use_stream in (False, True):
            body = dict(model="qwen3.8-flash-next", store=True, stream=use_stream,
                        messages=[dict(role="user", content="q")], tools=deepcopy(LOOKUP_TOOLS),
                        request_id="request-1", cancel_token="a"*64)
            wire = stream(tool_deltas()) if use_stream else json.dumps(whole()).encode()

            def send(method, tags, length=len(wire), data=wire, **extra):
                api.opener.reset_mock()
                response = Response(data, "text/event-stream" if use_stream else "application/json")
                for value in tags:
                    response.headers["X-Q4T-Chat-History"] = value
                response.headers["Content-Length"] = str(length)
                api.opener.open.return_value = response
                options = {} if method == api.complete else self.creation_options()
                return method(body, with_history_id=True, **options, **extra)

            for method in (api.complete, api.create_stored_completion, api.recover_stored_completion):
                captured = []
                answer = send(method, [tag], sink=captured.append)
                self.assertEqual(answer["completion"].message["tool_calls"], [CALL])
                self.assertEqual(answer["history_id"], tag)
                self.assertEqual(b"".join(captured), wire)
                for tags in ([], [tag, tag], ["A"*32], ["bad"]):
                    with self.assertRaises(client.ProtocolError):
                        send(method, tags)
                    api.opener.open.assert_called_once()
                with self.assertRaises(client.ProtocolError):
                    send(method, [tag], length=len(wire)+1)
                with self.assertRaises(client.ProtocolError):
                    send(method, [tag], length=len(wire)-6, data=wire[:-6])
            send(api.recover_stored_completion, [tag], expected_history_id=tag)
            with self.assertRaises(client.ProtocolError):
                send(api.recover_stored_completion, ["b"*32], expected_history_id=tag)
            api.opener.open.assert_called_once()
            api.opener.reset_mock()
            with self.assertRaises(client.ProtocolError):
                api.complete(dict(body, store=False), with_history_id=True)
            with self.assertRaises(client.ProtocolError):
                api.recover_stored_completion(body, **self.creation_options(), expected_history_id="bad")
            api.opener.open.assert_not_called()

    def test_chat_score_recovery_rejects_underflow_before_get_or_replay(self):
        api = client.ChatClient("https://q4t.invalid/v1")
        api.opener = MagicMock()
        body = dict(model="qwen3.8-flash-next", store=True, stream=True,
                    messages=[dict(role="user", content="q")], logprobs=True, top_logprobs=1,
                    request_id="request-1", cancel_token="a"*64)
        alt = dict(token="A", bytes=[65], logprob=-1)
        token = dict(alt, logprob=0, top_logprobs=[alt])
        scores = dict(content=[token], refusal=None)
        saved = whole(dict(role="assistant", content="A"), "stop")
        saved["choices"][0]["logprobs"] = scores
        part = chunk(dict(content="A"))
        part["choices"][0]["logprobs"] = scores
        prefix = frame(chunk(dict(role="assistant", content=""))) + frame(part)
        replay = prefix + frame(chunk({}, "stop")) + frame(dict(
            id=saved["id"], model=saved["model"], object="chat.completion.chunk",
            choices=[], usage=saved["usage"])) + b"data: [DONE]\r\n\r\n"
        for get in (True, False):
            def recover(seen):
                api.opener.reset_mock()
                if get:
                    api.opener.open.return_value = Response(json.dumps(saved).encode(), "application/json")
                    return api.stored_completion(saved["id"], body, received_sse=seen)
                api.opener.open.return_value = Response(replay)
                return api.recover_stored_completion(body, received_sse=seen, **self.creation_options())

            for literal in (b"1e-400", b"-1e-400", b"true", b"1e-30", b"-1e309"):
                for value in (b"0", b"-1"):
                    seen = prefix.replace(b'"logprob": '+value, b'"logprob": '+literal)
                    with self.assertRaises(client.ProtocolError):
                        recover(seen)
                    api.opener.open.assert_not_called()
            rounded = prefix.replace(b'"logprob": -1', b'"logprob": -0.99999999999999999')
            self.assertEqual(recover(rounded).logprobs, scores)
            api.opener.open.assert_called_once()
            with self.assertRaisesRegex(client.ProtocolError, "conflicts"):
                recover(prefix.replace(b'"logprob": -1', b'"logprob": -0.75'))
            api.opener.open.assert_called_once()

    def test_chat_recovery_matches_received_arguments_across_different_splits(self):
        api = client.ChatClient("https://q4t.invalid/v1")
        api.opener = MagicMock()
        body = dict(model="qwen3.8-flash-next", store=True, stream=True,
                    messages=[dict(role="user", content="q")], tools=LOOKUP_TOOLS,
                    request_id="request-1", cancel_token="a"*64)
        first = frame(chunk(dict(role="assistant", reasoning_content="思")))
        partial = dict(index=0, id="call-0", type="function",
                       function=dict(name="lookup", arguments='{"key":"au'))
        seen = first + frame(chunk(dict(tool_calls=[partial])))
        complete = stream(tool_deltas())
        diagnostic = frame(dict(error=dict(message="busy", type="server_error", code="busy", param=None)))
        done = b"data: [DONE]\r\n\r\n"
        with self.assertRaises(client.RemoteError):
            client.read_sse(io.BytesIO(seen + diagnostic + done))
        for get in (True, False):
            def recover(prefix):
                api.opener.reset_mock()
                if get:
                    api.opener.open.return_value = Response(json.dumps(whole()).encode(), "application/json")
                    return api.stored_completion("request-1", body, received_sse=prefix)
                api.opener.open.return_value = Response(complete)
                return api.recover_stored_completion(body, received_sse=prefix, **self.creation_options())

            for prefix in (first, seen + b"data: \xe4\xb8", complete, seen + diagnostic,
                           seen + diagnostic + done, complete.removesuffix(done) + diagnostic):
                self.assertEqual(recover(prefix).message, MESSAGE)
                api.opener.open.assert_called_once()
            for prefix in (seen.replace(b"au", b"XX"), seen.replace(b"call-0", b"call-9"),
                           seen.replace(b"call-0", b"call-9") + diagnostic + done,
                           seen.replace(b"lookup", b"look"), first.replace("思".encode(), b"?"),
                           complete.replace(b'"finish_reason": "tool_calls"', b'"finish_reason": "length"'),
                           complete.replace(b'": 10,', b'": 11,').replace(b'": 14,', b'": 15,')):
                with self.assertRaisesRegex(client.ProtocolError, "conflicts"):
                    recover(prefix)
                api.opener.open.assert_called_once()
            for prefix in (b"", b"data: {", b": note\n\n", first + b"data: }\n\n",
                           first.replace(b"request-1", b"other"), complete + b"data: {",
                           diagnostic, first + diagnostic * 2, first + diagnostic + done * 2,
                           first + diagnostic + b": \xff\r\n\r\n", first + b"data: \xe4X",
                           first + diagnostic + first, complete + diagnostic,
                           first + diagnostic.replace(b'"param": null', b'"param": 9'),
                           first + diagnostic.replace(b'{"error"', b'{"choices":[],"error"')):
                with self.assertRaises(client.ProtocolError):
                    recover(prefix)
                api.opener.open.assert_not_called()

    def test_chat_stream_receipts_bind_each_choice_and_finished_outputs(self):
        event = chunk(dict(role="assistant", content="a"))
        event["choices"].append(dict(index=1, delta=dict(role="assistant", content="b"),
                                     finish_reason="stop"))
        body = dict(model=event["model"], stream=True, n=2)
        value = whole(dict(role="assistant", content="ab"), finish="stop")
        value["choices"].append(dict(index=1, message=dict(role="assistant", content="b"),
                                     finish_reason="stop"))
        state = client._received_stream(frame(event), body, None)
        for content, valid in (("b", True), ("bc", False), ("a", False)):
            value["choices"][1]["message"]["content"] = content
            answer = client.read_json(io.BytesIO(json.dumps(value).encode()))
            if valid:
                client._check_received_stream(state, answer)
            else:
                with self.assertRaises(client.ProtocolError):
                    client._check_received_stream(state, answer)

    def test_filtered_stream_with_no_content_delta_matches_null_get_only(self):
        request = dict(model="qwen3.8-flash-next", stream=True, store=True)
        api = client.ChatClient("https://q4t.invalid/v1")
        api.opener = MagicMock()
        def recover(content, finish, deltas=()):
            value = whole(dict(role="assistant", content=content), finish=finish)
            api.opener.open.return_value = Response(json.dumps(value).encode(), "application/json")
            return api.stored_completion("request-1", request,
                                         received_sse=stream(deltas, finish=finish))
        self.assertIsNone(recover(None, "content_filter").message["content"])
        for content, finish, deltas in [(None, "stop", ()), ("x", "content_filter", ()),
                                         (None, "content_filter", [dict(content="x")])]:
            with self.assertRaisesRegex(client.ProtocolError, "conflicts"):
                recover(content, finish, deltas)

    def test_chat_receipt_requires_original_and_explicit_capability_before_send(self):
        api = client.ChatClient("https://q4t.invalid/v1")
        api.opener = MagicMock()
        body = dict(model="qwen3.8-flash-next", store=True, messages=[dict(role="user", content="q")],
                    request_id="request-1", cancel_token="a"*64)
        options = self.creation_options()
        for send in (api.create_stored_completion, api.recover_stored_completion):
            for key in [None, "", " ", ",", "a,b", "a\n", "é", "a"*256]:
                with self.assertRaises(client.ProtocolError):
                    send(body, **dict(options, key=key))
            for field in ("header", "requires_store", "claim_before_preparation", "lookup_field",
                          "lookup_value", "replay", "stream", "missing_receipt"):
                bad = self.creation_options()
                del bad["capabilities"]["application_state"]["stored_chat_creation_receipt"][field]
                with self.assertRaises(client.ProtocolError):
                    send(body, **bad)
            for patch in [dict(store=False), dict(store=1), dict(model="other"),
                          dict(q4t_replay_only=False), dict(q4t_replay_only=True)]:
                with self.assertRaises(client.ProtocolError):
                    send(dict(body, **patch), **options)
        with self.assertRaises(client.ProtocolError):
            api.recover_stored_completion(body, completion_id="other", **options)
        api.opener.open.assert_not_called()

    def test_chat_recovery_cannot_fall_back_to_generation(self):
        api = client.ChatClient("https://q4t.invalid/v1")
        api.opener = MagicMock()
        body = dict(model="qwen3.8-flash-next", store=True, messages=[dict(role="user", content="q")],
                    tools=LOOKUP_TOOLS)
        identifier = "chatcmpl-auto-" + "a"*32
        for received, expected in [(identifier, None), (identifier, identifier),
                                   ("other", None), (identifier, "chatcmpl-auto-" + "b"*32)]:
            api.opener.reset_mock()
            api.opener.open.return_value = Response(
                json.dumps(whole(identifier=received)).encode(), "application/json")
            def recover():
                return api.recover_stored_completion(body, completion_id=expected, **self.creation_options())
            if received == identifier and expected in (None, identifier):
                self.assertEqual(recover().id, identifier)
            else:
                with self.assertRaises(client.ProtocolError):
                    recover()
            api.opener.open.assert_called_once()
        api.opener.reset_mock()
        api.opener.open.side_effect = urllib.error.HTTPError(
            api.base, 409, "conflict", {}, io.BytesIO(b'{"error":{"code":"stored_write_outcome_unknown"}}'))
        with self.assertRaises(client.RemoteError):
            api.recover_stored_completion(body, **self.creation_options())
        api.opener.open.assert_called_once()

    def test_partial_or_ambiguous_response_cannot_authorize_a_tool_or_cancel(self):
        api = client.ChatClient("https://q4t.invalid/v1")
        body = dict(model="qwen3.8-flash-next", messages=[dict(role="user", content="q")],
                    tools=LOOKUP_TOOLS, request_id="request-1", cancel_token="a"*64)
        for raw, mime, status, run in (
                (json.dumps(whole()).encode(), "application/json", 200,
                 lambda: api.complete(dict(body, stream=False))),
                (stream(tool_deltas()), "text/event-stream", 200,
                 lambda: api.complete(dict(body, stream=True))),
                (b'{"cancel_requested":true}', "application/json", 202,
                 lambda: api.cancel(body))):
            good = mime.upper() + "; charset=utf-8"
            with patch.object(api, "_post", return_value=Response(raw, good, status)) as post:
                self.assertTrue(run())
                post.assert_called_once()
            for field, value in (("content-range", "bytes 0-9/1000"),
                                 ("Content-Type", "text/plain"),
                                 ("Content-Type", good), (None, None)):
                invalid = Response(raw, good if field else good + ", text/plain", status)
                if field:
                    invalid.headers[field] = value
                with self.subTest(mime=mime, field=field, status=status), \
                        patch.object(api, "_post", return_value=invalid) as post:
                    with self.assertRaises(client.ProtocolError):
                        run()
                    post.assert_called_once()

    def test_citation_uri_before_tool_dispatch_and_feedback(self):
        edge = "x:" + "界" * 2730
        cite = dict(url=edge, title="", start_index=1, end_index=2)
        refs = [dict(type="url_citation", url_citation=cite)]
        msg = dict(MESSAGE, content="答🌱", annotations=refs)
        result = completion(msg)
        self.assertEqual(client.append_tool_results([], result, {"call-0": "ok"})[0], msg)
        for bad in (edge + "a", "/docs", "x:bad\tline", "x:\x7f", "1x:a", "bad_1:t"):
            with self.subTest(bad=bad[:15]):
                cite["url"] = bad
                with self.assertRaises(client.ProtocolError):
                    completion(msg)
                raw = stream([{"content": "答🌱", "annotations": refs}, *tool_deltas()])
                with self.assertRaises(client.ProtocolError):
                    client.read_sse(io.BytesIO(raw))
                altered = deepcopy(result)
                altered.message["annotations"] = refs
                validator = MagicMock(return_value=None)
                with self.assertRaises(client.ProtocolError):
                    client.prepare_tool_calls(altered, {"lookup": validator})
                validator.assert_not_called()
                for append in (client.append_tool_results, client.append_tool_errors):
                    with self.assertRaises(client.ProtocolError):
                        append([], altered, {"call-0": "review"})

    def test_citation_positions_are_integers_in_the_original_text(self):
        cite = dict(url="x:log", title="", start_index=1.0, end_index=Decimal("3.00"))
        parts = [dict(type="text", text="北🌱"), dict(type="refusal", refusal="乙")]
        message = dict(role="assistant", content=parts,
                       annotations=[dict(type="url_citation", url_citation=cite)])
        saved = client.dump_json(message)
        sent = client.make_request([message], [])["messages"][0]
        self.assertEqual(client.dump_json(message), saved)
        self.assertEqual(client.dump_json(sent), saved)
        for token in ("0e2147483647", "-0e-2147483648"):
            cite["start_index"] = Decimal(token)
            sent = client.make_request([message], [])["messages"][0]
            self.assertEqual(client.dump_json(sent), client.dump_json(message))
        for value in (False, None, 1.5, Decimal("1.00000000000000001"), -1.0, 4.0,
                      Decimal("0e2147483648"), Decimal("-0e-2147483649"),
                      Decimal("NaN"), Decimal("1e1000000"), float("inf")):
            with self.subTest(value=value), self.assertRaises(client.ProtocolError):
                cite["start_index"] = value
                client.make_request([message], [])

    def test_json_and_split_stream_keep_exact_citation_positions(self):
        item = dict(type="url_citation", url_citation=dict(
            url="x:log", title="", start_index="#start", end_index=2))
        msg = dict(role="assistant", content="北🌱", annotations=[item])
        reply = json.dumps(whole(msg, "stop")).encode()
        events = stream([dict(content=msg["content"]), dict(annotations=[item])], finish="stop")
        for raw, read in ((reply, client.read_json), (events, client.read_sse)):
            for token in (b"1e0", b"1.00", b"10e-1"):
                turn = read(io.BytesIO(raw.replace(b'"#start"', token)))
                self.assertEqual(turn.message["annotations"][0]["url_citation"]["start_index"], 1)
                client.make_request(client.append_final([], turn), [])
            for token in (b"1.00000000000000001", b"1e-400", b"1.2", b"true", b"null"):
                with self.subTest(token=token), self.assertRaises(client.ProtocolError):
                    read(io.BytesIO(raw.replace(b'"#start"', token)))
        prefix = events.split(b'"finish_reason": "stop"')[0].replace(b'"#start"', b"1e-400")
        with self.assertRaisesRegex(client.ProtocolError, "citation offset"):
            client._received_stream(prefix, dict(model="qwen3.8-flash-next", stream=True), None)

    def test_citation_uri_saved_assistant_parts_keep_offsets(self):
        cite = dict(url="q4t+test.1-a:资料", title="🌱", start_index=1, end_index=3)
        parts = [dict(type="text", text="甲🌱"), dict(type="refusal", refusal="乙")]
        history = [dict(role="assistant", content=parts,
                        annotations=[dict(type="url_citation", url_citation=cite)])]
        original = deepcopy(history)
        self.assertEqual(client.make_request(history, [])["messages"], original)
        self.assertEqual(history, original)
        for patch in (dict(end_index=4), dict(url="relative"), dict(url="x:y\n")):
            with self.subTest(patch=patch), self.assertRaises(client.ProtocolError):
                cite.update(patch)
                client.make_request(history, [])
            cite.update(original[0]["annotations"][0]["url_citation"])
        self.assertEqual(client.make_request([dict(role="assistant", content=None,
                                                   annotations=[])], [])["messages"][0]["annotations"], [])

    def test_chat_tool_identity_matches_history(self):
        edge = "界" * 85 + "A"
        for kind, name in (("function", edge), ("custom", "c" * 64),
                           ("legacy", "l-" * 32)):
            legacy = kind == "legacy"
            finish = "function_call" if legacy else "tool_calls"
            payload = dict(name=name, **({"input": ""} if kind == "custom"
                                         else {"arguments": "{}"}))
            call = dict(id=edge, type=kind, **{kind: payload})
            body = dict(function_call=payload) if legacy else dict(tool_calls=[call])
            message = dict(role="assistant", content=None, **body)
            result = completion(message, finish)
            key = name if legacy else edge
            validators = {name: lambda _: None}
            plan = client.prepare_tool_calls(result, validators, custom_validators=validators)
            self.assertEqual(plan[0].call_id, key)
            self.assertEqual(client.append_tool_results([], result, {key: "ok"})[0], message)

            def deltas(end):
                first = dict(payload, name=name[:-1])
                suffix = dict(name=name[-1:] + end)
                if legacy:
                    return [dict(function_call=p) for p in (first, suffix)]
                return [dict(tool_calls=[dict(call, index=0, **{kind: first})]),
                        dict(tool_calls=[dict(index=0, **{kind: suffix})])]

            wire = stream(deltas(""), finish=finish)
            self.assertEqual(client.read_sse(io.BytesIO(wire)).message, message)
            for suffix in ("x", "\n", "<"):
                with self.assertRaises(client.ProtocolError):
                    client.read_sse(io.BytesIO(stream(deltas(suffix), finish=finish)),
                                    preserve_tool_arguments=True)
            for bad in (name + "a", "a\n", "a<", "b>", "a\x7f",
                        "a\x00" if kind == "function" else "界"):
                payload["name"] = bad
                with self.assertRaises(client.ProtocolError):
                    completion(message, finish)
            payload["name"] = name
            if not legacy:
                call["id"] += "a"
                with self.assertRaises(client.ProtocolError):
                    completion(message, finish)
                with self.assertRaises(client.ProtocolError):
                    client.read_sse(io.BytesIO(stream(deltas(""))))

    def test_chat_tool_identity_precedes_dispatch_and_feedback(self):
        result = completion()
        bad = dict(deepcopy(CALL), id="🧰" * 64 + "x")
        result.message["tool_calls"].append(bad)
        validator = MagicMock(return_value=None)
        with self.assertRaises(client.ProtocolError):
            client.prepare_tool_calls(result, {"lookup": validator})
        validator.assert_not_called()
        for append in (client.append_tool_results, client.append_tool_errors):
            with self.assertRaises(client.ProtocolError):
                append([], result, {"call-0": "ok", bad["id"]: "ok"})
        # Parallel legacy controls still constrain names on modern replies.
        name = "search.records"
        result = completion()
        result.message["tool_calls"][0]["function"]["name"] = name
        client.validate_tool_selection(dict(tools=[dict(type="function", function=dict(name=name))]), result)
        with self.assertRaises(client.ProtocolError):
            client.validate_tool_selection(dict(functions=[dict(name=name)], parallel_tool_calls=True), result)


    def test_empty_modern_list_on_legacy_call_is_only_omitted_in_history(self):
        legacy = dict(role="assistant", content=None,
                      function_call=dict(name="read", arguments="{}"))
        saved = [dict(legacy, tool_calls=[]), dict(role="function", name="read", content="ok")]
        turn = completion(saved[0], "function_call")
        expected = [legacy, saved[1]]
        self.assertEqual(client.append_tool_results([], turn, {"read": "ok"}), expected)
        self.assertEqual(client.make_request(saved, [])["messages"], expected)
        self.assertEqual(turn.message["tool_calls"], [])
        self.assertEqual(saved[0]["tool_calls"], [])
        normal = [dict(role="assistant", content="done", tool_calls=[])]
        self.assertEqual(client.make_request(normal, [])["messages"], normal)
        for invalid in ([CALL], {}, False, ""):
            both = [dict(legacy, tool_calls=invalid), saved[1]]
            self.assertEqual(client.make_request(both, [])["messages"], both)
            with self.assertRaises(client.ProtocolError):
                completion(both[0], "function_call")

    def test_nullable_response_calls_project_to_request_history(self):
        for extra in ({"content": "交易"}, {"refusal": "denied"},
                      {"audio": dict(id="audio_one", expires_at=42,
                                     transcript="交易", data="AQ==")}):
            msg = dict({"role": "assistant", "content": None}, **extra)
            reply = completion(dict(msg, tool_calls=None), "stop")
            projected = client.append_final([], reply)[0]
            self.assertEqual(reply.message, dict(msg, tool_calls=None))
            if "audio" in msg:
                msg["audio"] = {"id": "audio_one"}
            self.assertEqual(projected, msg)
        legacy = dict(role="assistant", content=None,
                      function_call=dict(name="read", arguments="{}"))
        turn = completion(dict(legacy, tool_calls=None), "function_call")
        self.assertEqual(client.append_tool_results([], turn, {"read": "ok"}),
                         [legacy, dict(role="function", name="read", content="ok")])
        saved = [dict(legacy, tool_calls=None), dict(role="function", name="read", content="ok")]
        self.assertEqual(client.make_request(saved, [])["messages"], [legacy, saved[1]])
        self.assertIn("tool_calls", saved[0])
        for value, finish in ((None, "tool_calls"), (False, "stop"), ("", "stop"),
                              ({}, "stop")):
            with self.assertRaises(client.ProtocolError):
                completion(dict(role="assistant", content="x", tool_calls=value), finish)
        with self.assertRaises(client.ProtocolError):
            client.read_sse(io.BytesIO(stream([{"tool_calls": None}], finish="stop")))

    def test_audio_json_stream_and_followup_history(self):
        audio = dict(id="audio_turn-1", expires_at=42, transcript="早安", data="AAEC/w==")
        for content in (None, audio["transcript"]):
            msg = dict(role="assistant", content=content, audio=audio)
            deltas = [dict(content=content), dict(audio={"id": audio["id"]}),
                      dict(audio={"transcript": "早", "data": "AA"}),
                      dict(audio={"transcript": "安", "data": "EC/w=="}),
                      dict(audio={"expires_at": 42})]
            left = completion(msg, "stop")
            right = client.read_sse(io.BytesIO(stream(deltas, finish="stop")))
            self.assertEqual(left.message, msg)
            self.assertEqual(right.message, msg)
            history = [dict(role="user", content="问候")]
            self.assertEqual(client.append_final(history, right), history + [
                dict(role="assistant", content=content, audio={"id": audio["id"]})])
            self.assertEqual(right.message["audio"], audio)
            self.assertEqual(len(history), 1)

    def test_audio_matches_requested_projection_and_spoken_choices(self):
        api = client.ChatClient("http://127.0.0.1:8080")
        audio = dict(id="audio_one", expires_at=42, transcript="早安", data="AAEC/w==")
        msg = dict(role="assistant", content="早安", audio=audio)
        options = dict(modalities=["audio", "text"], audio=dict(voice="ryan", format="pcm16"))
        request = dict(messages=[dict(role="user", content="hi")], model="qwen3.8-flash-next")
        spoken = dict(request, **options)
        audio_only = dict(spoken, modalities=["audio"])
        refusal = dict(msg, content=None, refusal="早安")
        for body, message, finish, valid in (
                (spoken, msg, "stop", True), (spoken, refusal, "stop", True),
                (spoken, dict(refusal, refusal="no"), "stop", False),
                (audio_only, dict(msg, content=None), "stop", True),
                (audio_only, msg, "stop", False),
                (spoken, dict(msg, content=None), "stop", False),
                (spoken, dict(msg, content="different"), "length", False),
                (spoken, dict(msg, audio=None), "stop", False),
                (spoken, dict(msg, content=None, audio=None), "content_filter", True),
                (spoken, msg, "content_filter", False), (request, msg, "stop", False),
                (dict(spoken, modalities=["audio", "audio"]), msg, "stop", False),
                (dict(request, modalities=["audio"]), msg, "stop", False),
                (dict(spoken, modalities=None), msg, "stop", False)):
            with self.subTest(body=body, finish=finish, valid=valid):
                raw = json.dumps(whole(message, finish)).encode()
                with patch.object(api, "_post", return_value=Response(raw, "application/json")):
                    if valid:
                        self.assertEqual(api.complete(body).message, message)
                    else:
                        with self.assertRaises(client.ProtocolError):
                            api.complete(body)
        record = whole(dict(msg, audio=None), "stop")
        record["usage"]["completion_tokens_details"] = dict(audio_tokens=1)
        with patch.object(api, "_post", return_value=Response(json.dumps(record).encode(), "application/json")):
            with self.assertRaisesRegex(client.ProtocolError, "audio usage"):
                api.complete(request)

    def test_audio_capture_cannot_rewrite_requested_modalities(self):
        api = client.ChatClient("http://127.0.0.1:8080")
        body = dict(messages=[dict(role="user", content="hi")], model="qwen3.8-flash-next",
                    stream=True, modalities=["text", "audio"],
                    audio={"format": "pcm16", "voice": "ryan"})
        wire = stream([dict(content="早安")], finish="stop")
        def capture(_):
            body["modalities"][:] = ["text"]
            body.pop("audio", None)
        with patch.object(api, "_post", return_value=Response(wire)):
            with self.assertRaisesRegex(client.ProtocolError, "missing requested Chat audio"):
                api.complete(body, sink=capture)
        self.assertEqual(body["modalities"], ["text"])

    def test_saved_reasoning_alias_projects_only_a_shadowing_null(self):
        user = dict(role="user", content="query")
        for key, other in (("reasoning", "reasoning_content"),
                           ("reasoning_content", "reasoning")):
            for text in ("trace_17", ""):
                message = dict(role="assistant", content="ok", **{key: text, other: None})
                original = deepcopy(message)
                expected = dict(role="assistant", content="ok", **{key: text})
                saved = [user, message]
                self.assertEqual(client.make_request(saved, [])["messages"], [user, expected])
                self.assertEqual(client.with_json_schema(dict(messages=saved), dict(type="object"))
                                 ["messages"][1], expected)
                final = completion(message, "stop")
                self.assertEqual(client.append_final([user], final)[-1], expected)
                self.assertEqual(final.message, original)
                turn = dict(role="assistant", content=None, tool_calls=[CALL],
                            **{key: text, other: None})
                reply = completion(turn)
                for append in (client.append_tool_results, client.append_tool_errors):
                    out = append(saved, reply, {"call-0": "ok"})
                    self.assertEqual(out[1], expected)
                    self.assertNotIn(other, out[2])
                    self.assertEqual(out[2][key], text)
                self.assertEqual(reply.message, turn)
                self.assertEqual(message, original)
        for a, b in (("a", "b"), ("x", "x"), (None, None), (None, False)):
            saved = [user, dict(role="assistant", content="ok", reasoning=a, reasoning_content=b)]
            self.assertEqual(client.make_request(saved, [])["messages"], saved)

    def test_saved_audio_history_is_projected_on_every_followup_path(self):
        audio = dict(id="audio_voice", expires_at=42, transcript="你好", data="AQ==")
        user = dict(role="user", content=[dict(type="input_audio",
                    input_audio=dict(data="Ag==", format="wav"))])
        saved = [user, dict(role="assistant", content=None, audio=audio, tool_calls=None),
                 dict(role="assistant", content="ok", audio=None)]
        original = deepcopy(saved)
        expected = [user, dict(role="assistant", content=None, audio={"id": audio["id"]}),
                    saved[2]]
        projected = client.make_request(saved, [])["messages"]
        self.assertEqual(projected, expected)
        self.assertEqual(client.make_request(projected, [])["messages"], expected)
        schema = client.with_json_schema(dict(messages=saved), dict(type="object"))
        self.assertEqual(schema["messages"][1:], expected[1:])
        for append in (client.append_tool_results, client.append_tool_errors):
            result = append(saved, completion(), {"call-0": "finished"})
            self.assertEqual(result[:len(saved)], expected)
            self.assertEqual(result[-1]["tool_call_id"], "call-0")
        final = completion(dict(role="assistant", content="ok"), "stop")
        self.assertEqual(client.append_final(saved, final)[:-1], expected)
        projected[1]["audio"]["id"] = "audio_changed"
        self.assertEqual(saved, original)

    def test_saved_audio_checks_exact_expiry_before_projecting_the_id(self):
        audio = dict(id="audio_one", data="AQ==", transcript="hi")
        history = [dict(role="assistant", content=None, audio=audio)]
        for value in (42.0, Decimal("420e-1"), 2**53 - 1):
            audio["expires_at"] = value
            sent = client.make_request(history, [])["messages"]
            self.assertEqual(sent[0]["audio"], dict(id="audio_one"))
            self.assertIs(audio["expires_at"], value)
        for value in (0, False, None, Decimal("42.00000000000000001"), 2**53):
            audio["expires_at"] = value
            with self.assertRaises(client.ProtocolError):
                client.make_request(history, [])

    def test_complete_transcript_checked_before_projection_and_tool_validation(self):
        full = "界" * ((1 << 20) // 3) + "x"
        audio = dict(id="audio_ok", expires_at=42, transcript=full, data="AQ==")
        saved = [dict(role="assistant", content=None, audio=audio)]
        self.assertEqual(client.make_request(saved, [])["messages"][0]["audio"],
                         {"id": "audio_ok"})
        turn = completion()
        turn.message["audio"] = audio
        checks = []
        for text in ("", "a\0b", full + "x"):
            audio["transcript"] = text
            with self.assertRaisesRegex(client.ProtocolError, "transcript"):
                client.make_request(saved, [])
            with self.assertRaisesRegex(client.ProtocolError, "transcript"):
                client.prepare_tool_calls(turn, {"lookup": checks.append})
            self.assertEqual(turn.message["audio"]["transcript"], text)
        self.assertEqual(checks, [])

    def test_saved_audio_cannot_hide_invalid_fields_behind_a_valid_id(self):
        audio = dict(id="audio_ok", expires_at=42, transcript="hi", data="AQ==")
        for invalid in ({}, False, dict(id="bad"), dict(id="audio_ok", data="AQ=="),
                        dict(audio, extra=None), dict(audio, data="!"), dict(audio, expires_at=0),
                        dict(audio, transcript=False), dict(audio, id="audio_")):
            msg = dict(role="assistant", content=None, audio=invalid)
            with self.subTest(audio=invalid), self.assertRaises(client.ProtocolError):
                client.make_request([msg], [])

    def test_audio_rejects_corrupt_data_and_incomplete_stream(self):
        audio = dict(id="audio_one", expires_at=42, transcript="hello", data="AQ==")
        msg = dict(role="assistant", content=None, audio=audio)
        for bad in ({"id": "other"}, {"id": "audio_a\n"}, {"expires_at": True},
                    {"expires_at": 1 << 53}, {"data": "AQ==@@"}, {"data": "AR=="},
                    {"data": ""}, {"transcript": None}, {"unknown": 0}):
            with self.subTest(bad=bad), self.assertRaises(client.ProtocolError):
                completion(dict(msg, audio={**audio, **bad}), "stop")
        for delta in ({"id": "audio_conflict"}, {"expires_at": 41}, {}, {"other": 1}):
            with self.subTest(delta=delta), self.assertRaises(client.ProtocolError):
                client.read_sse(io.BytesIO(stream([{"audio": audio}, {"audio": delta}],
                                                  finish="stop")))
        for field in audio:
            with self.subTest(missing=field), self.assertRaises(client.ProtocolError):
                fragment = {k: v for k, v in audio.items() if k != field}
                client.read_sse(io.BytesIO(stream([{"audio": fragment}], finish="stop")))
        with self.assertRaises(client.ProtocolError):
            client.read_sse(io.BytesIO(stream([{"audio": audio}], finish="stop")
                                      .split(b"data: [DONE]")[0]))

    def test_audio_usage_without_reasoning_or_cache_counts(self):
        wire = whole(dict(role="assistant", content="ok"), "stop")
        usage = dict(prompt_tokens=20, completion_tokens=10, total_tokens=30,
                     completion_tokens_details={"audio_tokens": 6},
                     prompt_tokens_details={"audio_tokens": 2},
                     q4t_audio_synthesis={"input_tokens": 3, "output_tokens": 7})
        def read(counts):
            return client.read_json(io.BytesIO(json.dumps({**wire, "usage": counts}).encode()))
        self.assertEqual(read(usage).usage, usage)
        for field, changes in (
            ("completion_tokens_details", {"audio_tokens": 8}),
            ("prompt_tokens_details", {"audio_tokens": 21}),
            ("q4t_audio_synthesis", {"input_tokens": 21, "output_tokens": 7}),
            ("q4t_audio_synthesis", {"input_tokens": True, "output_tokens": 7}),
            ("q4t_audio_synthesis", {"input_tokens": 3}),
            ("q4t_thinking_budget", {"limit": 1, "consumed": 0, "forced_closure_tokens": 0}),
        ):
            with self.subTest(field=field, changes=changes), self.assertRaises(client.ProtocolError):
                read({**usage, field: changes})

    def test_usage_details_are_bounded_before_returning_tools(self):
        prompt = dict(image_tokens=4, text_tokens=6, cache_write_tokens=5, cached_tokens=3)
        counts = dict(USAGE, prompt_tokens_details=prompt, completion_tokens_details=dict(text_tokens=4))
        packets = stream(tool_deltas())

        def read_json(value):
            return client.read_json(io.BytesIO(json.dumps(dict(whole(), usage=value)).encode()))

        def read_sse(value):
            return client.read_sse(io.BytesIO(packets.replace(json.dumps(USAGE).encode(),
                                                             json.dumps(value).encode())))

        for read in (read_json, read_sse):
            self.assertEqual(read(counts).usage, counts)
            for side, keys, limit in (("prompt_tokens_details", ("image_tokens", "text_tokens",
                                                                  "cache_write_tokens"), 10),
                                      ("completion_tokens_details", ("text_tokens",), 4)):
                with self.assertRaises(client.ProtocolError):
                    read({**counts, side: None})
                for key in keys:
                    for bad in (None, -1, False, 0.1, "1", limit + 1):
                        with self.subTest(side=side, key=key, bad=bad), self.assertRaises(client.ProtocolError):
                            read({**counts, side: {key: bad}})
            with self.assertRaises(client.ProtocolError):
                read(dict(counts, prompt_tokens=2**53 - 1, total_tokens=2**53 + 3))

    def test_wire_usage_integer_notation_never_rounds_a_counter(self):
        usage = dict(prompt_tokens=10, completion_tokens=4, total_tokens=14,
                     completion_tokens_details=dict(text_tokens="counter"))
        raw = json.dumps(dict(whole(), usage=usage)).replace('"prompt_tokens": 10', '"prompt_tokens": 1e1')

        def read(token):
            return client.read_json(io.BytesIO(raw.replace('"counter"', token).encode())).usage

        for token in ("4.0", "40e-1"):
            counts = read(token)
            self.assertIs(type(counts["prompt_tokens"]), int)
            self.assertEqual(counts["completion_tokens_details"]["text_tokens"], 4)
        for token in ("4.00000000000000000001", "1e-1000", "9007199254740992.0"):
            with self.assertRaises(client.ProtocolError):
                read(token)

    def test_chat_integer_wire_limits_include_interrupted_events(self):
        request = dict(model="qwen3.8-flash-next", stream=True)
        body = json.dumps(whole()).encode()
        events = stream(tool_deltas())
        end = events.index(b"\r\n\r\n") + 4
        for token, valid in ((b"0.0E+2147483647", True), (b"-0.0e-2147483648", True),
                             (b"0.0E+2147483648", False), (b"-0e-2147483649", False),
                             (b"0." + b"0" * 16382, True), (b"0." + b"0" * 16383, False)):
            def raw(data):
                return data.replace(b'"index": 0', b'"index": ' + token, 1)
            for read in (lambda: client.read_json(io.BytesIO(raw(body))),
                         lambda: client.read_sse(io.BytesIO(raw(events))),
                         lambda: client._received_stream(raw(events[:end]), request, "request-1")):
                with self.subTest(token=token[:16], size=len(token)):
                    if valid:
                        read()
                    else:
                        with self.assertRaises(client.ProtocolError):
                            read()

    def test_stream_indices_keep_original_tool_text_and_prefix(self):
        arguments = '{"index":1.0000000000000000001, "bytes":[0.25]}'
        call = dict(CALL, index="#tool", function=dict(name="lookup", arguments=arguments))
        raw = stream([dict(tool_calls=[call])]).replace(b'"index": 0', b'"index": 0e0')
        request = dict(model="qwen3.8-flash-next", stream=True)
        prefix = raw.split(b'"finish_reason": "tool_calls"')[0]
        final = client.read_sse(io.BytesIO(raw.replace(b'"#tool"', b'0.0')))
        self.assertEqual(final.message["tool_calls"][0]["function"]["arguments"], arguments)
        for token in (b"-0.0", b"0e2"):
            state = client._received_stream(prefix.replace(b'"#tool"', token), request, final.id)
            client._check_received_stream(state, final)
        for token in (b"true", b"1e-400", b"1e0", b"-1", b"1.5"):
            with self.subTest(token=token), self.assertRaises(client.ProtocolError):
                client._received_stream(prefix.replace(b'"#tool"', token), request, final.id)
        with self.assertRaises(client.ProtocolError):
            client._check_received_stream(client._received_stream(
                prefix.replace(b'"#tool"', b"0").replace(b"0.25", b"0.26"), request, final.id), final)

    def test_rechecked_integer_fields_keep_other_numbers_and_choice_order(self):
        first = dict(index=0.0, message=dict(role="assistant", content="A"), finish_reason="stop")
        event = dict(whole(), created=42.0, choices=[dict(first, index=1.0), first])
        event["usage"]["completion_tokens_details"] = dict(reasoning_tokens=1.0)
        event["usage"]["q4t_thinking_budget"] = dict(limit=1.0, consumed=1.0, forced_closure_tokens=0.0)
        event["usage"]["unrelated"] = dict(index=0.5)
        before = client.dump_json(event)
        view = client._chat_numbers(event)
        self.assertEqual(client.parse_completion(event), client.parse_completion(view))
        self.assertEqual([c["index"] for c in client.parse_completion(view).choices], [0, 1])
        self.assertEqual(client.dump_json(event), before)
        self.assertIs(view["usage"]["unrelated"], event["usage"]["unrelated"])
        for change in (dict(consumed=0.0), dict(limit=0.0), dict(consumed=True)):
            bad = deepcopy(event)
            bad["usage"]["q4t_thinking_budget"].update(change)
            with self.assertRaises(client.ProtocolError):
                client.read_json(io.BytesIO(client.dump_json(bad).encode()))

    def test_preparation_and_thinking_usage_in_json_and_sse(self):
        fixture = Path(__file__).resolve().parents[2] / "tests/fixtures/chat_usage_accounting.json"
        cases = json.loads(fixture.read_bytes())
        response = whole(dict(role="assistant", content="ok"), "stop")
        events = [chunk(dict(role="assistant", content="ok")), chunk({}, "stop")]
        def read_json(usage):
            return client.read_json(io.BytesIO(json.dumps(dict(response, usage=usage)).encode()))
        def read_sse(usage):
            end = dict(events[-1], choices=[], usage=usage)
            return client.read_sse(io.BytesIO(b"".join(frame(e) for e in [*events, end])
                                              + b"data: [DONE]\n\n"))
        for read in (read_json, read_sse):
            self.assertEqual(read(cases["usage"]).usage, cases["usage"])
            for group in ("invalid_shape", "inconsistent_counts"):
                for name, patch in cases[group].items():
                    with self.subTest(reader=read.__name__, case=name), self.assertRaises(client.ProtocolError):
                        read({**cases["usage"], **patch})

    def test_stream_obfuscation_preserves_tools_usage_and_request_options(self):
        events = [chunk(dict(role="assistant", content=""))]
        events.extend(chunk(delta) for delta in tool_deltas())
        events.append(chunk({}, "tool_calls"))
        for event in events:
            event["obfuscation"] = "a1" * 127
        events.append(dict(id="request-1", model="qwen3.8-flash-next",
            object="chat.completion.chunk", choices=[], usage=deepcopy(USAGE)))
        wire = b"".join(frame(event) for event in events) + b"data: [DONE]\r\n\r\n"
        expected = completion()
        self.assertEqual(asdict(client.read_sse(io.BytesIO(wire))), asdict(expected))
        api = client.ChatClient("http://127.0.0.1:8080")
        body = client.make_request([dict(role="user", content="q")], LOOKUP_TOOLS)
        body["request_id"] = "request-1"
        for padding in (True, False):
            body["stream_options"] = dict(include_usage=True, include_obfuscation=padding)
            with patch.object(api, "_post", return_value=Response(wire)) as post:
                self.assertEqual(asdict(api.complete(body)), asdict(expected))
                self.assertEqual(post.call_args.args[1]["stream_options"],
                                 body["stream_options"])
        for options in ({"include_usage": True, "include_obfuscation": None},
                        {"include_usage": 0}, {"include_usage": True, "typo": True}):
            body["stream_options"] = options
            with patch.object(api, "_post") as post, self.assertRaises(client.ProtocolError):
                api.complete(body)
            post.assert_not_called()

    def test_nullable_stream_flag_uses_json_without_rewriting_the_request(self):
        api = client.ChatClient("http://localhost")
        base = dict(model="qwen3.8-flash-next", messages=[dict(role="user", content="q")],
                    tools=LOOKUP_TOOLS)
        for fields in ({}, {"stream": None}, {"stream": False}):
            for options in ({}, {"stream_options": None}):
                body = {**base, **fields, **options}
                original = deepcopy(body)
                wire = Response(json.dumps(whole()).encode(), "application/json")
                with self.subTest(body=body), patch.object(api, "_post", return_value=wire) as post:
                    result = api.complete(body)
                    self.assertEqual(post.call_args.args[1], original)
                    self.assertEqual(body, original)
                    self.assertEqual(result.message["tool_calls"], [CALL])
            with self.subTest(fields=fields), patch.object(api, "_post") as post, \
                    self.assertRaises(client.ProtocolError):
                api.complete({**base, **fields, "stream_options": {}})
            post.assert_not_called()
        for flag in (0, 1, "", "false", [], {}):
            with self.subTest(flag=flag), patch.object(api, "_post") as post, \
                    self.assertRaises(client.ProtocolError):
                api.complete(dict(base, stream=flag))
            post.assert_not_called()

    def test_chat_with_default_stream_options_preserves_tools_without_usage(self):
        chunks = [chunk(dict(role="assistant")), *(chunk(d) for d in tool_deltas()),
                  chunk({}, "tool_calls")]
        wire = b"".join(map(frame, chunks)) + b"data: [DONE]\n\n"
        api = client.ChatClient("http://127.0.0.1:8080")
        base = dict(model="qwen3.8-flash-next", messages=[dict(role="user", content="q")],
                    stream=True, tools=LOOKUP_TOOLS)
        built = client.make_request(base["messages"], [], include_usage=False)
        self.assertEqual(built["stream_options"], {"include_usage": False})
        for fields in ({}, {"stream_options": None}, {"stream_options": {}},
                       {"stream_options": {"include_usage": False}},
                       {"stream_options": {"include_obfuscation": False}}):
            request = {**base, **fields}
            with self.subTest(fields=fields), patch.object(
                    api, "_post", return_value=Response(wire)) as post:
                result = api.complete(request)
                self.assertEqual(post.call_args.args[1], request)
                self.assertIsNone(result.usage)
                self.assertEqual(result.id, "request-1")
                self.assertEqual(result.message["tool_calls"], [CALL])
        for fields in ({"stream_options": {"include_usage": True}},
                       {"request_id": "different", "cancel_token": "a" * 64}):
            with patch.object(api, "_post", return_value=Response(wire)) as post, \
                    self.assertRaises(client.ProtocolError):
                api.complete({**base, **fields})
            post.assert_called_once()
        for partial in (wire.removesuffix(b"data: [DONE]\n\n"),
                        b"".join(map(frame, chunks[:-1])) + b"data: [DONE]\n\n"):
            with self.assertRaises(client.ProtocolError):
                client.read_sse_chunks([partial], require_usage=False)

    def test_optional_stream_usage_validates_supplied_counts_and_all_choices(self):
        frames = [chunk({"role": "assistant"}), chunk({"content": "A"}),
                  chunk({}, "stop")]
        for event in frames:
            first = event["choices"][0]
            event["choices"].append(dict(first, index=1))
        done = b"data: [DONE]\n\n"
        raw = b"".join(map(frame, frames))
        def read(wire):
            return client.read_sse_chunks([wire[:3], wire[3:]], require_usage=False)
        self.assertIsNone(read(raw + done).select(1).usage)
        usage = {**frames[-1], "choices": [], "usage": USAGE}
        self.assertEqual(read(raw + frame(usage) + done).select(0).usage, USAGE)
        with self.assertRaises(client.ProtocolError):
            read(raw + frame({**usage, "usage": {"total_tokens": 0}}) + done)
        with self.assertRaises(client.ProtocolError):
            client.read_sse(io.BytesIO(raw + done))
        with self.assertRaises(client.ProtocolError):
            client.read_json(io.BytesIO(json.dumps({**whole(), "usage": None}).encode()))

    def test_refusal_json_stream_history_and_incomplete_are_preserved(self):
        message = dict(role='assistant', content=None, refusal='不能提供✅')
        left = completion(message, 'stop')
        right = client.read_sse(io.BytesIO(stream(
            [{'refusal': '不能'}, {'refusal': '提供✅'}], finish='stop')))
        self.assertEqual(left.message, right.message)
        self.assertEqual(client.append_final([], right), [message])
        with self.assertRaises(client.ProtocolError):
            client.prepare_tool_calls(right, {})
        partial = client.read_sse(io.BytesIO(stream(
            [{'refusal': '不能'}], finish='length')))
        self.assertEqual(partial.message['refusal'], '不能')
        with self.assertRaises(client.ProtocolError):
            client.append_final([], partial)
        with self.assertRaises(client.ProtocolError):
            completion(dict(MESSAGE, refusal='no'), 'tool_calls')
        with self.assertRaises(client.ProtocolError):
            completion(dict(message, refusal=False), 'stop')

    def test_unbounded_zero_exponent_is_local_to_scores(self):
        token = dict(token="A", bytes=[65], logprob="#score", top_logprobs=[])
        scores = dict(content=None, refusal=[token])
        saved = whole(dict(role="assistant", content=None, refusal="A"), "stop")
        saved["choices"][0]["logprobs"] = scores
        part = chunk(dict(refusal="A"))
        part["choices"][0]["logprobs"] = scores
        prefix = frame(chunk(dict(role="assistant", content=""))) + frame(part)
        request = dict(model=saved["model"], stream=True, logprobs=True)
        for coef in ("0", "-0.0", "1", "-1"):
            for sign in ("+", "-"):
                literal = (coef + "e" + sign + "9"*24).encode()
                data = json.dumps(saved).encode().replace(b'"#score"', literal)
                seen = prefix.replace(b'"#score"', literal)
                if "1" in coef:
                    with self.assertRaises(client.ProtocolError):
                        client.read_json(io.BytesIO(data))
                    with self.assertRaises(client.ProtocolError):
                        client._received_stream(seen, request, saved["id"])
                else:
                    result = client.read_json(io.BytesIO(data))
                    self.assertEqual(result.logprobs["refusal"][0]["logprob"], 0)
                    client._check_received_stream(client._received_stream(seen, request, saved["id"]), result)
                    with self.assertRaises(client.ProtocolError):
                        client.read_json(io.BytesIO(data.replace(b'"index": 0', b'"index": '+literal)))

    def test_score_projection_keeps_raw_decimal_and_rejects_overflow(self):
        event = whole(dict(role="assistant", content="A"), "stop")
        token = dict(token="A", bytes=[65], logprob=Decimal("-0.99999999999999999"), top_logprobs=[])
        event["choices"][0]["logprobs"] = dict(content=[token], refusal=None)
        before = deepcopy(event)
        self.assertEqual(client.parse_completion(event).logprobs["content"][0]["logprob"], -1)
        self.assertEqual(event, before)
        token["logprob"] = -(2**53 + 1)
        self.assertEqual(client.parse_completion(event).logprobs["content"][0]["logprob"], -float(2**53))
        self.assertEqual(token["logprob"], -(2**53 + 1))
        for score in (Decimal("-1e-400"), -(10**500), Decimal("NaN"), Decimal("-Infinity")):
            token["logprob"] = score
            with self.assertRaises(client.ProtocolError):
                client.parse_completion(event)

    def test_refusal_probabilities_reassemble_without_content_alias(self):
        row = dict(token='no', logprob=-0.5, bytes=[110, 111], top_logprobs=[])
        parts = [chunk(dict(role='assistant', content='')),
                 chunk(dict(refusal='no')), chunk({}, 'stop')]
        parts[1]['choices'][0]['logprobs'] = dict(content=None, refusal=[row])
        parts[2]['choices'][0]['logprobs'] = dict(content=None, refusal=[])
        parts.append(dict(id='request-1', model='qwen3.8-flash-next',
            object='chat.completion.chunk', choices=[], usage=deepcopy(USAGE)))
        wire = b''.join(frame(v) for v in parts) + b'data: [DONE]\r\n\r\n'
        result = client.read_sse(io.BytesIO(wire))
        self.assertEqual(result.logprobs, dict(content=None, refusal=[row]))
        self.assertEqual(result.message, dict(role='assistant', content=None, refusal='no'))
        client.validate_logprobs_receipt(dict(logprobs=True, top_logprobs=None), result)
        for options in ({}, dict(logprobs=False), dict(logprobs=1),
                        dict(logprobs=True, top_logprobs=False)):
            with self.assertRaises(client.ProtocolError):
                client.validate_logprobs_receipt(options, result)

    def test_probability_output_is_bound_to_each_choice_and_original_request(self):
        api = client.ChatClient("http://127.0.0.1:8080")
        request = dict(model="qwen3.8-flash-next", messages=[dict(role="user", content="hi")],
                       n=2, logprobs=True, top_logprobs=2)
        # Raw bytes need not concatenate to the parsed text at a token boundary.
        row = dict(token="abc!", logprob=-.5, bytes=[97, 98, 99, 33], top_logprobs=[])
        value = whole(dict(role="assistant", content="abc"), "stop")
        value["choices"][0]["logprobs"] = dict(content=[row], refusal=None)
        second = dict(deepcopy(value["choices"][0]), index=1)
        value["choices"].append(second)
        for scores in (second["logprobs"], None, dict(content=[], refusal=None),
                       dict(content=None, refusal=[row])):
            second["logprobs"] = scores
            wire = Response(json.dumps(value).encode(), "application/json")
            with patch.object(api, "_post", return_value=wire) as post:
                if scores and scores["content"]:
                    self.assertEqual(len(api.complete(request).choices), 2)
                else:
                    with self.assertRaisesRegex(client.ProtocolError, "logprobs"):
                        api.complete(request)
                post.assert_called_once()
        request.update(n=1, stream=True)
        def capture(_):
            request.update(logprobs=False, top_logprobs=None)
        with patch.object(api, "_post", return_value=Response(stream([dict(content="x")], finish="stop"))):
            with self.assertRaisesRegex(client.ProtocolError, "missing requested Chat logprobs"):
                api.complete(request, sink=capture)
        self.assertIs(request["logprobs"], False)

    def test_preflight_roundtrip_is_read_only_and_exact(self):
        request = dict(model="m", prompt="q", stream=True)
        expected = dict(object="q4t.chat.preflight", profile="q4t-preflight-v1",
            protocol_source_sha256="a" * 64, model="m", prompt_tokens=2,
            execution_guaranteed=False, prompt="q", token_ids=[1, 2])
        agent = client.ChatClient("http://localhost/v1")
        with patch.object(agent, "_post", return_value=Response(
                json.dumps(expected).encode(), "application/json")) as post:
            self.assertEqual(agent.preflight(request, include_prompt=True,
                include_token_ids=True, protocol_sha256="a" * 64), expected)
            post.assert_called_once_with("/chat/preflight", dict(request=request,
                include_prompt=True, include_token_ids=True), 30)
        self.assertEqual(request, dict(model="m", prompt="q", stream=True))

    def test_preflight_pins_model_and_audio_count_before_transport(self):
        fixture = (Path(__file__).resolve().parents[2] / "docs/evidence" /
                   "serve-chat-audio-projection-fix-20261118/http-02-preflight.wire")
        plan = dict(json.loads(fixture.read_bytes()), model="local",
                    requested_model="voice", protocol_source_sha256="a" * 64)

        def check(model, count, replacement, parts, reply=plan):
            request = dict(model=model, messages=[dict(role="user", content=[
                dict(type="input_audio") for _ in range(count)])])
            original = deepcopy(request)
            agent = client.ChatClient("http://localhost/v1")

            def reuse(outgoing, timeout):
                self.assertEqual(json.loads(outgoing.data)["request"], original)
                if replacement is None:
                    del request["model"]
                else:
                    request["model"] = replacement
                request["messages"][0]["content"][:] = [
                    dict(type="input_audio") for _ in range(parts)]
                return Response(json.dumps(reply).encode(), "application/json")

            with patch.object(agent, "_open", side_effect=reuse) as opened:
                try:
                    return agent.preflight(request)
                finally:
                    opened.assert_called_once()

        self.assertEqual(check("voice", 1, "next", 0), plan)
        with self.assertRaisesRegex(client.ProtocolError, "alias mismatch"):
            check("other", 1, "voice", 1)
        with self.assertRaisesRegex(client.ProtocolError, "audio parts mismatch"):
            check("voice", 2, "voice", 1)
        with self.assertRaisesRegex(client.ProtocolError, "input mode mismatch"):
            check("voice", 0, "voice", 1)
        direct = dict(plan)
        del direct["requested_model"]
        with self.assertRaisesRegex(client.ProtocolError, "model mismatch"):
            check("other", 1, None, 1, direct)

    def test_audio_preflight_exposes_bound_with_or_without_historical_identity(self):
        raw = Path(__file__).resolve().parents[2] / "docs/evidence/serve-chat-audio-projection-fix-20261118/http-02-preflight.wire"
        old = json.loads(raw.read_bytes())
        req = {"model": "speech-alias", "messages": [{"role": "user", "content": [{"type": "input_audio"}]}]}
        current = dict(old, model="local", requested_model="speech-alias", protocol_source_sha256="a" * 64)
        agent = client.ChatClient("http://localhost/v1")

        def check(plan, request=req, pin=None):
            with patch.object(agent, "_post", return_value=Response(json.dumps(plan).encode(), "application/json")) as post:
                try:
                    return agent.preflight(request, include_prompt=True, include_token_ids=True, protocol_sha256=pin)
                finally:
                    post.assert_called_once_with("/chat/preflight", dict(request=request, include_prompt=True,
                                                                        include_token_ids=True), 30)

        self.assertEqual(check(old), old)
        self.assertEqual(check(current, pin="a" * 64), current)
        for bad in [dict(old, input=dict(old["input"], tokens=0)), dict(old, execution_guaranteed=True),
                    dict(old, token_ids=[]), dict(old, prompt_tokens=12288), dict(old, admission={}),
                    dict(old, audio=dict(parts=2, transcribed=False)), dict(old, model="local"),
                    dict(old, checks=dict(old["checks"], gpu_executed=0)), dict(old, checks={}),
                    dict(old, output=dict(old["output"], reserved_tokens=True)), dict(old, requested_model="alias"),
                    dict(current, requested_model="other"), dict(current, protocol_source_sha256="x" * 64)]:
            with self.subTest(bad=bad), self.assertRaises(client.ProtocolError):
                check(bad)
        for plan, request, pin in [(old, req, "a" * 64), (current, req, "b" * 64), (old, {}, None)]:
            with self.assertRaises(client.ProtocolError):
                check(plan, request, pin)

    def test_preflight_rejects_false_assurances_and_malformed_projection(self):
        good = dict(object="q4t.chat.preflight", profile="q4t-preflight-v1",
            protocol_source_sha256="a" * 64, model="m", prompt_tokens=1,
            execution_guaranteed=False)
        agent = client.ChatClient("http://localhost/v1")
        for fields in (dict(moderation={"scores_executed": True}), dict(checks={"gpu_executed": 0}),
            dict(admission={"slot_reserved": True}), dict(file_preparation={"snapshots_persisted": False,
                "model_steps": 1}), dict(execution_guaranteed=True), dict(prompt_tokens=True),
            dict(prompt_tokens=0), dict(profile="other"), dict(token_ids=[1]),
            dict(prompt="unsolicited"), dict(protocol_source_sha256="x"),
            dict(model="other")):
            with self.subTest(fields=fields), patch.object(agent, "_post",
                return_value=Response(json.dumps(dict(good, **fields)).encode(),
                                      "application/json")):
                with self.assertRaises(client.ProtocolError):
                    agent.preflight(dict(model="m", prompt="q"))
        with patch.object(agent, "_post") as post:
            with self.assertRaises(client.ProtocolError):
                agent.preflight({}, include_prompt=None)
            post.assert_not_called()

    def test_control_replies_check_lengths_before_returning(self):
        api = client.ChatClient("https://q4t.invalid/v1")
        config = dict(object="q4t.serve.config", profile="q4t-config-v1",
                      protocol_source_sha256="a" * 64)
        plan = dict(object="q4t.chat.preflight", profile="q4t-preflight-v1",
                    model="m", prompt_tokens=1, execution_guaranteed=False,
                    protocol_source_sha256="a" * 64)
        for call, reply, status in (
                (api.capabilities, capabilities(), 200),
                (api.configuration, config, 200),
                (lambda: api.preflight(dict(model="m", prompt="q")), plan, 200),
                (lambda: api.cancel(dict(request_id="req", cancel_token="a"*64)),
                 dict(cancel_requested=True), 202)):
            raw = client.dump_json(reply).encode()
            size = str(len(raw))
            for lengths, transfer, valid in (
                    ([size], None, True), (["00"+size], None, True), ([], "chunked", True),
                    ([str(len(raw)-1)], None, False), ([str(len(raw)+1)], None, False),
                    ([size, size], None, False), ([size], "chunked", False), (["-1"], None, False)):
                response = Response(raw, "application/json", status)
                for value in lengths:
                    response.headers["Content-Length"] = value
                if transfer:
                    response.headers["Transfer-Encoding"] = transfer
                with self.subTest(status=status, lengths=lengths, transfer=transfer), \
                        patch.object(api.opener, "open", return_value=response) as opened:
                    if valid:
                        self.assertEqual(call(), reply)
                    else:
                        with self.assertRaisesRegex(client.ProtocolError, "response length"):
                            call()
                    opened.assert_called_once()
                    self.assertTrue(response.closed)

    def test_effective_configuration_endpoint_and_no_fallback(self):
        expected = dict(object="q4t.serve.config", profile="q4t-config-v1",
                        protocol_source_sha256="a" * 64)
        agent = client.ChatClient("http://localhost/v1", api_key="key")
        with patch.object(agent, "_open", return_value=Response(
            json.dumps(expected).encode(), "application/json")) as opened:
            self.assertEqual(agent.configuration(), expected)
            req, timeout = opened.call_args.args
            self.assertEqual(req.full_url, "http://localhost/v1/config")
            self.assertEqual(req.method, "GET")
            self.assertEqual(req.headers["Authorization"], "Bearer key")
            self.assertEqual(timeout, 10)
        with patch.object(agent, "_post", side_effect=client.RemoteError(404,
            '{"error":{"message":"missing"}}')) as post:
            with self.assertRaises(client.RemoteError):
                agent.preflight({})
            self.assertEqual(post.call_count, 1)

    def test_stop_request_contract(self):
        messages = [dict(role="user", content="q")]
        for stop in (None, [], "END", ["中" * 85, "a", "a", "b"]):
            body = client.make_request(messages, [], stop=stop)
            if stop is None:
                self.assertNotIn("stop", body)
            else:
                self.assertEqual(body["stop"], stop)
        for stop in (True, 1, {}, "", "x" * 257, "中" * 86, "\ud800",
                     ["x", None], ["x", ""], ["x"] * 5):
            with self.subTest(stop=repr(stop)):
                with self.assertRaises(client.ProtocolError):
                    client.make_request(messages, [], stop=stop)
        request = client.make_request(messages, [], stop="x", session_id="a" * 64,
            json_schema=dict(type="object", properties={}, required=[],
                             additionalProperties=False))
        self.assertEqual(request["stop"], "x")
        self.assertEqual(request["session_id"], "a" * 64)
        self.assertEqual(request["response_format"]["type"], "json_schema")
        self.assertEqual(client.make_request(messages, [], stop=[],
                                             session_id="a" * 64)["stop"], [])

    def setUp(self):
        # These contracts must remain offline even if a future edit sends HTTP.
        self.network = patch("urllib.request.OpenerDirector.open",
                             side_effect=AssertionError("network forbidden"))
        self.network.start()
        self.addCleanup(self.network.stop)

    def test_chat_business_metadata_keeps_labels_and_unicode_limits(self):
        def read(labels):
            return client.read_json(io.BytesIO(json.dumps(dict(whole(), metadata=labels)).encode()))
        for labels in (None, {}, {"🚀" * 64: "中" * 512}, {str(i): "x" for i in range(16)}):
            self.assertEqual(read(labels).metadata, labels)
        for labels in ({"x": None}, {"x": "中" * 513}, {"🚀" * 65: "x"}, [], {str(i): "" for i in range(17)}):
            with self.assertRaises(client.ProtocolError):
                read(labels)

    def test_response_creation_time_and_actual_tier_survive_json_and_sse(self):
        value = whole()
        for tier in ("auto", "default", "flex", "scale", "priority", "fast", None):
            raw = json.dumps(dict(value, created=0, service_tier=tier)).encode()
            result = client.read_json(io.BytesIO(raw))
            self.assertEqual((result.created, result.service_tier), (0, tier))
        absent = client.read_json(io.BytesIO(json.dumps(value).encode()))
        self.assertIsNone(absent.created)
        self.assertIsNone(absent.service_tier)
        template = json.dumps(dict(value, created="__STAMP__")).encode()
        def timestamp(token):
            return client.read_json(io.BytesIO(template.replace(b'"__STAMP__"', token))).created
        self.assertEqual(timestamp(b"1.0"), 1)
        self.assertEqual(timestamp(b"1e3"), 1000)
        with self.assertRaises(client.ProtocolError):
            timestamp(b"1.000000000000000000000000000001")
        for fields in ({"created": True}, {"created": None}, {"created": 1.2},
                       {"service_tier": ""}, {"service_tier": {"tier": "priority"}}):
            with self.assertRaises(client.ProtocolError):
                client.read_json(io.BytesIO(json.dumps(dict(value, **fields)).encode()))

        packets = [dict(chunk({"role": "assistant"}), created=9, service_tier=None),
                   dict(chunk({"content": "ok"}), created=9), dict(chunk({}, "stop"), created=9)]
        for packet in packets:
            packet["choices"].append(dict(packet["choices"][0], index=1))
        terminal = dict(packets[-1], choices=[], usage=USAGE, service_tier="flex")
        def read(frames):
            return client.read_sse(io.BytesIO(b"".join(frame(v) for v in frames) + b"data: [DONE]\n\n"))
        result = read(packets + [terminal])
        self.assertEqual((result.created, result.service_tier), (9, "flex"))
        self.assertEqual((result.select(1).created, result.select(1).service_tier), (9, "flex"))
        for wrong in (dict(created=10), dict(service_tier="priority")):
            altered = [dict(packets[0], **wrong)] + packets[1:] + [terminal]
            with self.assertRaises(client.ProtocolError):
                read(altered)

    def test_stream_and_json_preserve_message_and_usage(self):
        raw = stream(tool_deltas())
        captured = io.BytesIO()
        result = client.read_sse(io.BytesIO(raw), sink=captured.write)
        self.assertEqual(result, completion())
        self.assertEqual(result.message, MESSAGE)
        self.assertEqual(captured.getvalue(), raw)
        self.assertEqual(USAGE, result.usage)

    def test_reasoning_alias_roundtrip_and_hidden_output(self):
        message = deepcopy(MESSAGE)
        message["reasoning"] = message.pop("reasoning_content")
        deltas = [{"reasoning": "思"}, {"reasoning": "考\n"},
                  {"tool_calls": [dict(index=0, **deepcopy(CALL))]}]
        result = client.read_sse(io.BytesIO(stream(deltas)))
        self.assertEqual(result, completion(message))
        history = [{"role": "user", "content": "query"}]
        following = client.append_tool_results(history, result,
                                               {"call-0": "result"})
        self.assertEqual(following[1], message)
        hidden = deepcopy(message)
        del hidden["reasoning"]
        self.assertEqual(client.read_sse(io.BytesIO(stream(deltas[2:]))),
                         completion(hidden))
        self.assertEqual(result.usage, USAGE)

    def test_reasoning_fields_cannot_mix_or_switch(self):
        for values in (("same", "same"), ("", ""), ("first", "second")):
            for fields in (("reasoning", "reasoning_content"),
                           ("reasoning_content", "reasoning")):
                mixed = dict(zip(fields, values))
                message = dict(role="assistant", content="answer", **mixed)
                with self.assertRaises(client.ProtocolError):
                    completion(message, "stop")
                for deltas in ([mixed], [{k: v} for k, v in mixed.items()]):
                    with self.assertRaises(client.ProtocolError):
                        client.read_sse(io.BytesIO(stream(deltas, finish="stop")))
        # Null placeholders are not a second active reasoning field.
        self.assertEqual(completion(dict(role="assistant", content="answer",
            reasoning="why", reasoning_content=None), "stop").message["reasoning"],
            "why")

    def test_reasoning_request_options_are_explicit(self):
        history = [dict(role="user", content="query")]
        default = client.make_request(history, [])
        self.assertNotIn("reasoning_field", default)
        self.assertNotIn("include_reasoning", default)
        request = client.make_request(history, [], reasoning_field="reasoning",
                                      include_reasoning=False)
        self.assertEqual(request["reasoning_field"], "reasoning")
        self.assertIs(request["include_reasoning"], False)
        for kwargs in (dict(reasoning_field="unknown"),
                       dict(include_reasoning=0), dict(include_reasoning="false")):
            with self.assertRaises(client.ProtocolError):
                client.make_request(history, [], **kwargs)

    def test_thinking_budget_input_and_usage(self):
        body = client.make_request([dict(role="user", content="q")], [],
                                   thinking_token_budget=0)
        self.assertEqual(body["thinking_token_budget"], 0)
        for bad in (True, -1, 1.1, 2147483648, "1"):
            with self.assertRaises(client.ProtocolError):
                client.make_request([dict(role="user", content="q")], [],
                                    thinking_token_budget=bad)
        usage = dict(prompt_tokens=10, completion_tokens=9, total_tokens=19,
            completion_tokens_details=dict(reasoning_tokens=6),
            q4t_thinking_budget=dict(limit=5, consumed=5, forced_closure_tokens=1))
        self.assertEqual(client._usage(usage), usage)
        for changes in (dict(consumed=6), dict(forced_closure_tokens=15),
                        dict(limit=True), dict(consumed=-1)):
            invalid = deepcopy(usage)
            invalid["q4t_thinking_budget"].update(changes)
            with self.assertRaises(client.ProtocolError):
                client._usage(invalid)
        for reasoning in (True, -1, 10, None):
            invalid = deepcopy(usage)
            invalid["completion_tokens_details"]["reasoning_tokens"] = reasoning
            with self.assertRaises(client.ProtocolError):
                client._usage(invalid)

    def test_generation_receipt_is_bound_to_all_choices_and_allows_optional_usage(self):
        answer = whole(dict(role="assistant", content="ok"), "stop")
        answer["choices"].append(dict(index=1, finish_reason="stop",
            message=dict(role="assistant", content="ok", reasoning="sample")))
        answer["usage"].update(completion_tokens_details=dict(reasoning_tokens=1),
            q4t_thinking_budget=dict(limit=0, consumed=0, forced_closure_tokens=1))
        result = client.read_json(io.BytesIO(json.dumps(answer).encode()))
        request = dict(n=2, thinking_token_budget=0, reasoning_field="reasoning")
        client.validate_output_receipts(request, result)
        for change in (dict(thinking_token_budget=None), dict(thinking_token_budget=False),
                       dict(thinking_token_budget=1), dict(include_reasoning=False),
                       dict(reasoning_field="reasoning_content")):
            with self.subTest(change=change), self.assertRaises(client.ProtocolError):
                client.validate_output_receipts(dict(request, **change), result)
        raw = stream([dict(content="ok")], finish="stop")
        raw = b"".join(ln for ln in raw.splitlines(keepends=True) if b'"usage": {' not in ln)
        optional = client.read_sse(io.BytesIO(raw), require_usage=False)
        client.validate_output_receipts(dict(thinking_token_budget=0), optional)

    def test_prediction_usage_is_required_as_a_pair_even_when_both_counts_are_zero(self):
        value = whole(dict(role="assistant", content="ok"), "stop")
        request = dict(prediction=dict(type="content", content=""))
        def parse():
            return client.read_json(io.BytesIO(json.dumps(value).encode()))
        with self.assertRaisesRegex(client.ProtocolError, "prediction usage"):
            client.validate_output_receipts(request, parse())
        value["usage"]["completion_tokens_details"] = dict(
            accepted_prediction_tokens=0, rejected_prediction_tokens=0)
        client.validate_output_receipts(request, parse())
        with self.assertRaisesRegex(client.ProtocolError, "prediction usage"):
            client.validate_output_receipts(dict(prediction=None), parse())

    def test_fragmented_interleaved_tools_and_unicode(self):
        deltas = [{"content": "前言\n", "reasoning_content": "思"},
            {"reasoning_content": "考\n", "tool_calls": [dict(index=0,
                id="one", type="function", function=dict(name="look", arguments='{'))]},
            {"tool_calls": [dict(index=1, id="two", type="function",
                function=dict(name="lookup", arguments='{"key":"第二个"}'))]},
            {"tool_calls": [dict(index=0, function=dict(name="up",
                arguments='"key":"audit"}'))]}]
        result = client.read_sse(io.BytesIO(stream(deltas)))
        self.assertEqual(result.message["content"], "前言\n")
        self.assertEqual(result.message["reasoning_content"], "思考\n")
        calls = result.message["tool_calls"]
        self.assertEqual([c["id"] for c in calls], ["one", "two"])
        self.assertEqual(calls[0]["function"], CALL["function"])
        self.assertEqual(json.loads(calls[1]["function"]["arguments"]),
                         {"key": "第二个"})

    def test_sse_does_not_redirect_started_tools(self):
        for kind in ("function", "custom", "legacy"):
            key = "input" if kind == "custom" else "arguments"
            finish = "function_call" if kind == "legacy" else "tool_calls"
            definitions = [dict(name="read"), dict(name="read_more")]
            request = dict(model="qwen3.8-flash-next", stream=True, store=True)
            if kind == "legacy":
                request["functions"] = definitions
            else:
                request["tools"] = [dict(type=kind, **{kind: d}) for d in definitions]

            def wire(first, second):
                deltas = []
                for i, payload in enumerate((first, second)):
                    if kind == "legacy":
                        deltas.append(dict(function_call=payload))
                    else:
                        call = dict(index=0, **{kind: payload})
                        if not i:
                            call.update(id="id", type=kind)
                        deltas.append(dict(tool_calls=[call]))
                return stream(deltas, finish=finish)

            with self.subTest(kind=kind):
                raw = wire({key: "{", "name": "read"}, {"name": "_more", key: "}"})
                result = client.read_sse(io.BytesIO(raw))
                check = MagicMock(return_value=None)
                validators = {"read": check, "read_more": check}
                with self.assertRaisesRegex(client.ProtocolError, "name changed"):
                    client.prepare_tool_calls(result, validators, custom_validators=validators)
                check.assert_not_called()
                with self.assertRaisesRegex(client.ProtocolError, "name changed"):
                    client.validate_tool_selection(request, result, preserve_tool_arguments=True)
                api = client.ChatClient("https://q4t.invalid/v1")
                api.opener = MagicMock()
                prefix = raw.split(b'"finish_reason": "' + finish.encode())[0]
                with self.assertRaisesRegex(client.ProtocolError, "name changed"):
                    api.stored_completion("request-1", request, received_sse=prefix)
                api.opener.open.assert_not_called()
                for first, second in (
                        ({"name": "read", key: ""}, {key: "{}", "name": "_more"}),
                        ({"name": "rea", key: "{"}, {"name": "d_more", key: "}"}),
                        ({"name": "read_more", key: "{"}, {"name": "", key: "}"})):
                    valid = client.read_sse(io.BytesIO(wire(first, second)))
                    client.validate_tool_selection(request, valid)
                    plan = client.prepare_tool_calls(valid, validators, custom_validators=validators)
                    self.assertEqual(plan[0].name, "read_more")

    def test_prefix_and_replay_keep_both_name_boundaries_until_dispatch(self):
        api = client.ChatClient("https://q4t.invalid/v1")
        api.opener = MagicMock()
        for kind in ("function", "legacy", "custom"):
            key = "input" if kind == "custom" else "arguments"
            finish = "function_call" if kind == "legacy" else "tool_calls"
            spec = dict(name="read_more")
            body = dict(model="qwen3.8-flash-next", stream=True, store=True, request_id="request-1",
                        cancel_token="a"*64, messages=[dict(role="user", content="q")])
            if kind == "legacy":
                body["functions"] = [spec]
            else:
                body["tools"] = [dict(type=kind, **{kind: spec})]

            def fields(payload, index=None):
                if kind == "legacy":
                    return dict(function_call=payload)
                call = {kind: payload}
                if index is not None:
                    call["index"] = 0
                if index != 1:
                    call.update(type=kind, id="c")
                return dict(tool_calls=[call])

            prefix = stream([fields({"name": "read", key: "{"}, 0),
                             fields({"name": "_more", key: "}"}, 1)], finish=finish)
            replay = stream([fields({"name": "read_", key: "{"}, 0),
                             fields({"name": "more", key: "}"}, 1)], finish=finish)
            msg = dict(role="assistant", content=None, **fields({"name": "read_more", key: "{}"}))
            for get in (True, False):
                with self.subTest(kind=kind, get=get):
                    captured = prefix.split(b"\r\n\r\n")
                    seen = b"\r\n\r\n".join(captured[:3]) + b"\r\n\r\n"
                    if get:
                        api.opener.open.return_value = Response(
                            json.dumps(whole(msg, finish)).encode(), "application/json")
                        result = api.stored_completion("request-1", body, received_sse=seen)
                    else:
                        api.opener.open.return_value = Response(replay)
                        result = api.recover_stored_completion(body, received_sse=seen, **self.creation_options())
                    check = MagicMock(return_value=None)
                    for name in (["read"] if get else ["read", "read_"]):
                        validators = {name: check, "read_more": check}
                        with self.assertRaisesRegex(client.ProtocolError, "name changed"):
                            client.prepare_tool_calls(result, validators, custom_validators=validators)
                    check.assert_not_called()
                    valid = {"read_more": check}
                    client.prepare_tool_calls(result, valid, custom_validators=valid)
                    check.assert_called_once()

    def test_recovered_name_boundary_only_affects_its_own_choice(self):
        api = client.ChatClient("https://q4t.invalid/v1")
        api.opener = MagicMock()
        body = dict(model="qwen3.8-flash-next", stream=True, store=True, n=2,
                    tools=[dict(type="function", function=dict(name="read_more"))])
        call = dict(id="one", type="function", function=dict(name="read_more", arguments="{}"))
        msg = dict(role="assistant", content=None, tool_calls=[call])
        saved = whole(msg)
        saved["choices"].insert(0, dict(saved["choices"][0], index=1))
        api.opener.open.return_value = Response(json.dumps(saved).encode(), "application/json")
        events = [chunk(dict(role="assistant")),
                  chunk(dict(tool_calls=[dict(call, index=0, function=dict(name="read", arguments="{"))])),
                  chunk(dict(tool_calls=[dict(index=0, function=dict(name="_more", arguments="}"))]))]
        for event in events:
            event["choices"][0]["index"] = 1
        result = api.stored_completion("request-1", body, received_sse=b"".join(map(frame, events)))
        check = MagicMock(return_value=None)
        registry = {"read": check, "read_more": check}
        with self.assertRaisesRegex(client.ProtocolError, "name changed"):
            client.prepare_tool_calls(result.select(1), registry)
        check.assert_not_called()
        client.prepare_tool_calls(result.select(0), registry)
        check.assert_called_once()

    def test_sse_name_change_invalidates_batch_and_survives_choice_selection(self):
        first = dict(index=0, id="first", type="function", function=dict(name="read", arguments="{}"))
        second = dict(index=1, id="second", type="function", function=dict(name="read", arguments="{"))
        extra = dict(index=1, function=dict(name="_more", arguments="}"))
        events = [chunk(dict(role="assistant")), chunk(dict(tool_calls=[first, second])),
                  chunk(dict(tool_calls=[extra])), chunk({}, "tool_calls")]
        for event in events:
            choice = dict(event["choices"][0], index=1)
            event["choices"] = [choice]
        events[0]["choices"].append(dict(index=0, delta=dict(role="assistant", content="ok"),
                                         finish_reason="stop"))
        result = client.read_sse(io.BytesIO(b"".join(map(frame, events)) + b"data: [DONE]\n\n"),
                                 require_usage=False)
        self.assertEqual(result.select(0).message["content"], "ok")
        check = MagicMock(return_value=None)
        with self.assertRaisesRegex(client.ProtocolError, "name changed"):
            client.prepare_tool_calls(result.select(1), {"read": check, "read_more": check})
        check.assert_not_called()

    def test_lf_multiline_data_and_comments(self):
        raw = stream([{"content": "你好"}], finish="stop").replace(b"\r\n", b"\n")
        first, rest = raw.split(b"\n\n", 1)
        event = json.loads(first[6:])
        first = b"\n".join(b"data: " + line.encode() for line in
                           json.dumps(event, indent=2).splitlines())
        raw = b": keepalive\n\n" + first + b"\n\n" + rest
        result = client.read_sse(io.BytesIO(raw))
        self.assertEqual(result.message, {"role": "assistant", "content": "你好"})

    def test_terminal_failures_never_return_a_completion(self):
        raw = stream(tool_deltas())
        packets = raw.split(b"\r\n\r\n")
        invalid = {
            "missing_done": raw.removesuffix(b"data: [DONE]\r\n\r\n"),
            "partial_done": raw[:-2],
            "missing_usage": b"\r\n\r\n".join(packets[:-3] + packets[-2:]),
            "early_done": b"data: [DONE]\r\n\r\n",
            "duplicate_done": raw + b"data: [DONE]\r\n\r\n",
            "event_after_done": raw + frame(chunk({"content": "late"})),
            "duplicate_finish": raw.replace(packets[-3],
                frame(chunk({}, "tool_calls")) + packets[-3]),
        }
        for name, wire in invalid.items():
            with self.subTest(name=name), self.assertRaises(client.ProtocolError):
                client.read_sse(io.BytesIO(wire))

    def test_error_after_complete_call_is_failure(self):
        wire = stream(tool_deltas()).replace(b"data: [DONE]", frame({
            "error": {"code": "response_parse_failed", "message": "truncated"}})
            + b"data: [DONE]")
        with self.assertRaises(client.RemoteError):
            client.read_sse(io.BytesIO(wire))

    def test_sse_line_endings_bom_and_exact_capture(self):
        wire = stream(tool_deltas())
        expected = client.read_sse(io.BytesIO(wire))
        frames = wire.split(b"\r\n\r\n")[:-1]
        for endings in ((b"\r",), (b"\n",), (b"\r\n",),
                        (b"\r", b"\r\n", b"\n")):
            body = b"\xef\xbb\xbf" + b"".join(
                frame + endings[i % len(endings)] * 2
                for i, frame in enumerate(frames))
            with self.subTest(endings=endings):
                capture = io.BytesIO()
                pieces = (body[i:i + 1] for i in range(len(body)))
                result = client.read_sse_chunks(pieces, sink=capture.write,
                                                max_bytes=len(body))
                self.assertEqual(result, expected)
                self.assertEqual(capture.getvalue(), body)
                with self.assertRaises(client.ProtocolError):
                    client.read_sse(io.BytesIO(body), max_bytes=len(body) - 1)
                last = endings[(len(frames) - 1) % len(endings)]
                with self.assertRaises(client.ProtocolError):
                    client.read_sse(io.BytesIO(body[:-len(last)]))

    def test_sse_counts_bom_and_original_delimiters_in_event_budget(self):
        wire = stream(tool_deltas())
        limit = 512
        for ending in (b"\r", b"\n", b"\r\n"):
            prefix = b"\xef\xbb\xbf:"
            padding = b"x" * (limit - len(prefix) - len(ending) * 2)
            for extra in (b"", b"x"):
                body = prefix + padding + extra + ending * 2 + wire
                pieces = (body[i:i + 1] for i in range(len(body)))
                with self.subTest(ending=ending, extra=extra):
                    if extra:
                        with self.assertRaises(client.ProtocolError):
                            client.read_sse_chunks(pieces, max_event_bytes=limit)
                    else:
                        self.assertEqual(client.read_sse_chunks(pieces, max_event_bytes=limit).usage, USAGE)
        for prefix in (b"\xef\xbb\xbf" * 2, b":ok\r\r\xef\xbb\xbf"):
            with self.assertRaises(client.ProtocolError):
                client.read_sse(io.BytesIO(prefix + wire))

    def test_must_read_through_eof(self):
        class BrokenEof(io.BytesIO):
            def read1(self, size=-1):
                value = super().read1(size)
                if not value:
                    raise ConnectionResetError("lost connection before EOF")
                return value
        with self.assertRaises(ConnectionResetError):
            client.read_sse(BrokenEof(stream(tool_deltas())))

    def test_stream_identity_order_and_types(self):
        invalid = [
            [{"tool_calls": [dict(index=1, **CALL)]}],
            [{"tool_calls": [dict(index=True, **CALL)]}],
            [{"tool_calls": [dict(index=0, **CALL), dict(index=1, **CALL)]}],
            [{"content": 2}],
            [{"role": "assistant"}],
            [{"function_call": {"name": "lookup"}}],
        ]
        for delta in invalid:
            with self.subTest(delta=delta), self.assertRaises(client.ProtocolError):
                client.read_sse(io.BytesIO(stream(delta)))
        wire = stream(tool_deltas()).replace(b'"request-1"', b'"changed"', 1)
        with self.assertRaises(client.ProtocolError):
            client.read_sse(io.BytesIO(wire))

    def test_tool_and_usage_validation(self):
        for args in ('[]', '{"key":1,"key":2}', '{"x":NaN}',
                     '{"x":Infinity}', '{"key":'):
            value = deepcopy(MESSAGE)
            value["tool_calls"][0]["function"]["arguments"] = args
            with self.subTest(args=args), self.assertRaises(client.ProtocolError):
                completion(value)
        for change in ({"total_tokens": 15}, {"prompt_tokens": True},
                       {"prompt_tokens_details": {"cached_tokens": 11}}):
            event = whole()
            event["usage"].update(change)
            with self.subTest(change=change), self.assertRaises(client.ProtocolError):
                client.read_json(io.BytesIO(json.dumps(event).encode()))
        for event in (whole(MESSAGE, "stop"),
                      whole(dict(role="assistant", content=""), "tool_calls")):
            with self.assertRaises(client.ProtocolError):
                client.read_json(io.BytesIO(json.dumps(event).encode()))

    def test_byte_limits_and_invalid_utf8(self):
        wire = stream(tool_deltas())
        for options in ({"max_bytes": len(wire) - 1}, {"max_event_bytes": 10}):
            with self.assertRaises(client.ProtocolError):
                client.read_sse(io.BytesIO(wire), **options)
        invalid = stream([{"content": "valid"}], finish="stop").replace(b"valid", b"\xff")
        with self.assertRaises(client.ProtocolError):
            client.read_sse(io.BytesIO(invalid))
        with self.assertRaises(client.ProtocolError):
            client.read_json(io.BytesIO(b" " * 20), max_bytes=10)
        for invalid_limit in (0, -1, True):
            with self.assertRaises(client.ProtocolError):
                client.read_sse(io.BytesIO(wire), max_bytes=invalid_limit)

    def test_length_is_observable_but_never_executable_or_final(self):
        result = completion(MESSAGE, "length")
        self.assertEqual(result.finish_reason, "length")
        with self.assertRaises(client.ProtocolError):
            client.prepare_tool_calls(result, {"lookup": demo.validate_lookup})
        with self.assertRaises(client.ProtocolError):
            client.append_tool_results([], result, {"call-0": "result"})
        with self.assertRaises(client.ProtocolError):
            client.append_final([], result)

    def test_length_retains_incomplete_arguments_without_validating_a_tool(self):
        for legacy in (False, True):
            with self.subTest(legacy=legacy):
                raw = '{"key":'
                function = dict(name='lookup', arguments=raw)
                call = dict(id='call-0', type='function', function=function)
                field = dict(function_call=function) if legacy else dict(tool_calls=[call])
                delta = field if legacy else dict(tool_calls=[dict(index=0, **call)])
                message = dict(role='assistant', content=None, **field)
                streamed = client.read_sse(io.BytesIO(stream([delta], finish='length')))
                for result in (completion(message, 'length'), streamed):
                    self.assertEqual(result.finish_reason, 'length')
                    for key, value in field.items():
                        self.assertEqual(result.message[key], value)
                    validate = MagicMock()
                    with self.assertRaises(client.ProtocolError):
                        client.prepare_tool_calls(result, {'lookup': validate})
                    validate.assert_not_called()
                    with self.assertRaises(client.ProtocolError):
                        client.append_tool_results([], result, {'lookup' if legacy else 'call-0': 'answer'})
                    with self.assertRaises(client.ProtocolError):
                        client.append_final([], result)
                with self.assertRaises(client.ProtocolError):
                    completion(message, 'function_call' if legacy else 'tool_calls')
                function['arguments'] = None
                with self.assertRaises(client.ProtocolError):
                    completion(message, 'length')

    def test_tool_plans_and_full_history_are_copied(self):
        result = completion()
        history = [{"role": "user", "content": "lookup"}]
        validator = MagicMock(side_effect=demo.validate_lookup)
        planned = client.prepare_tool_calls(result, {"lookup": validator})
        self.assertEqual(asdict(planned[0]), dict(call_id="call-0", name="lookup",
                                                arguments={"key": "audit"}))
        following = client.append_tool_results(history, result, {"call-0": "结果"})
        self.assertEqual(following[1], MESSAGE)
        self.assertEqual(following[2], dict(role="tool", tool_call_id="call-0",
                                          content="结果"))
        following[0]["content"] = "changed"
        following[1]["tool_calls"][0]["function"]["arguments"] = "{}"
        self.assertEqual(history[0]["content"], "lookup")
        self.assertEqual(result.message, MESSAGE)
        for results in ({}, {"other-id": "value"}, {"call-0": {"code": 1}}):
            with self.assertRaises(client.ProtocolError):
                client.append_tool_results(history, result, results)

    def test_tool_result_content_follows_call_dialect(self):
        marker = {"mode": "explicit", "ttl": "12h"}
        parts = [{"type": "text", "text": ""}, {"type": "text", "text": "资料\n",
                                               "prompt_cache_breakpoint": marker}]
        custom = dict(type="custom", id="c", custom=dict(name="read", input="raw"))
        result = completion(dict(MESSAGE, tool_calls=[CALL, custom]))
        following = client.append_tool_results([], result, {"c": "第二", "call-0": parts})
        self.assertEqual(following[1:], [dict(role="tool", tool_call_id="call-0", content=parts),
                                         dict(role="tool", tool_call_id="c", content="第二")])
        marker["ttl"] = "30m"
        self.assertEqual(following[1]["content"][1]["prompt_cache_breakpoint"]["ttl"], "12h")
        for bad in (None, [], {}, [None], [{"text": "no type"}], [{"type": "image_url"}],
                    [{"type": "text", "text": 0}], [{"type": "text", "text": "\ud800"}],
                    [{"type": "text", "text": "", "prompt_cache_breakpoint": None}],
                    [{"type": "text", "text": "", "extra": True}]):
            with self.subTest(bad=bad), self.assertRaises(client.ProtocolError):
                client.append_tool_results([], result, {"call-0": parts, "c": bad})
        legacy = completion(dict(role="assistant", content=None, function_call=CALL["function"]),
                            "function_call")
        for value in (None, "", "记录"):
            self.assertEqual(client.append_tool_results([], legacy, {"lookup": value})[-1],
                             dict(role="function", name="lookup", content=value))
        for results in ({}, {"lookup": parts}, {"lookup": None, "extra": None}):
            with self.assertRaises(client.ProtocolError):
                client.append_tool_results([], legacy, results)

    def test_native_tool_text_shorthand_keeps_omissions_and_validates_every_part(self):
        other = dict(type="custom", id="custom", custom=dict(name="read", input="raw"))
        turn = completion(dict(MESSAGE, tool_calls=[CALL, other]))
        parts = [dict(text=""), dict(text="资料😀", prompt_cache_breakpoint=dict(mode="explicit")),
                 dict(type="text", text="tail")]
        results = {"custom": parts, "call-0": parts}
        for append in (client.append_tool_results, client.append_tool_errors):
            with self.assertRaises(client.ProtocolError):
                append([], turn, results)
            batch = append([], turn, results, native_text_parts=True)
            self.assertEqual([row["tool_call_id"] for row in batch[1:]], ["call-0", "custom"])
            self.assertEqual([row["content"] for row in batch[1:]], [parts, parts])
            batch[1]["content"][1]["prompt_cache_breakpoint"].clear()
            self.assertEqual(batch[2]["content"][1], parts[1])
            for bad in (dict(text="x", type=None), dict(text=42), {}, dict(text="", foo=None),
                        dict(text="x", type=""), dict(text="x", prompt_cache_breakpoint=None)):
                with self.subTest(bad=bad), self.assertRaises(client.ProtocolError):
                    append([], turn, dict(results, custom=[*parts, bad]), native_text_parts=True)
            for bad_flag in (None, 1, "true"):
                with self.assertRaises(client.ProtocolError):
                    append([], turn, results, native_text_parts=bad_flag)
            legacy = completion(dict(role="assistant", content=None, function_call=CALL["function"]),
                                "function_call")
            with self.assertRaises(client.ProtocolError):
                append([], legacy, {"lookup": parts}, native_text_parts=True)

    def test_only_audio_expiry_can_omit_stream_finish_reason(self):
        expiry = chunk({"audio": {"expires_at": 42}})
        del expiry["choices"][0]["finish_reason"]
        raw = stream([{"audio": {"id": "audio_a", "data": "AQ==", "transcript": "a"}}],
                     finish="stop")
        done = frame(chunk({}, "stop"))
        with_expiry = raw.replace(done, frame(expiry) + done)
        self.assertEqual(client.read_sse(io.BytesIO(with_expiry)).message["audio"]["expires_at"], 42)
        bad = chunk({"content": "extra"})
        del bad["choices"][0]["finish_reason"]
        with self.assertRaisesRegex(client.ProtocolError, "missing finish_reason"):
            client.read_sse(io.BytesIO(with_expiry.replace(done, frame(bad) + done)))

    def test_opaque_argument_limit_uses_utf8_bytes(self):
        opaque = "😀" * (4 * 1024 * 1024)
        message = deepcopy(MESSAGE)
        fn = message["tool_calls"][0]["function"]
        fn["arguments"] = opaque
        reply = client.Completion("id", "model", message, "tool_calls", None)
        feedback = {"call-0": "invalid arguments"}
        self.assertEqual(client.append_tool_errors([], reply, feedback)[0], message)
        fn["arguments"] += "x"
        with self.assertRaisesRegex(client.ProtocolError, "tool argument byte limit"):
            client.append_tool_errors([], reply, feedback)

    def test_embedded_function_limits_before_validating_a_batch(self):
        def nested(n):
            return '{"p":' + '[' * n + ']' * n + '}'

        def wide(n):
            return '{"p":[' + ','.join(['0'] * n) + ']}'

        # Root object, key and array count as three values.
        for raw, valid in ((nested(63), True), (nested(64), False),
                           (wide(65533), True), (wide(65534), False),
                           (r'{"\ud800":1}', False), (r'{"p":"\udc00"}', False),
                           (r'{"p":"\q"}', False), (r'{"\u0":1}', False)):
            second = dict(CALL, id="b", function=dict(name="lookup", arguments=raw))
            calls = [CALL, second]
            message = dict(role="assistant", content=None, tool_calls=calls)
            wire = json.dumps(whole(message)).encode()
            frames = stream([dict(tool_calls=[dict(c, index=i) for i, c in enumerate(calls)])])
            for read in (lambda **kw: client.read_json(io.BytesIO(wire), **kw),
                         lambda **kw: client.read_sse_chunks([frames], **kw)):
                validator = MagicMock(return_value=None)
                if valid:
                    client.prepare_tool_calls(read(), {"lookup": validator})
                    self.assertEqual(validator.call_count, 2)
                    continue
                with self.assertRaises(client.ProtocolError):
                    read()
                result = read(preserve_tool_arguments=True)
                with self.assertRaises(client.ProtocolError):
                    client.prepare_tool_calls(result, {"lookup": validator})
                validator.assert_not_called()
                feedback = {"call-0": "batch skipped", "b": "invalid arguments"}
                self.assertEqual(client.append_tool_errors([], result, feedback)[0], message)

    def test_malformed_arguments_can_be_returned_to_model_without_dispatch(self):
        raw = '{"路径":'
        function = dict(name="lookup", arguments=raw)
        call = dict(id="c1", type="function", function=function)
        api = client.ChatClient("http://127.0.0.1:9000")
        for legacy in (False, True):
            finish = "function_call" if legacy else "tool_calls"
            ids = ["lookup"] if legacy else ["call-0", "c1"]
            calls = {"function_call": function} if legacy else {"tool_calls": [CALL, call]}
            msg = dict(role="assistant", content=None, **calls)
            delta = calls if legacy else {"tool_calls": [dict(index=i, **v) for i, v in enumerate(calls["tool_calls"])]}
            sse = stream([delta], finish=finish)
            full = json.dumps(whole(msg, finish)).encode()
            feedback = {id_: "invalid arguments; please issue a corrected call" for id_ in ids}
            for streaming, wire in ((False, full), (True, sse)):
                mime = "text/event-stream" if streaming else "application/json"
                body = dict(model="qwen3.8-flash-next", messages=[dict(role="user", content="read")], stream=streaming)
                body.update(dict(functions=[dict(name="lookup")]) if legacy else dict(tools=LOOKUP_TOOLS))
                with patch.object(api, "_post", return_value=Response(wire, mime)), self.assertRaises(client.ProtocolError):
                    api.complete(body)
                with patch.object(api, "_post", return_value=Response(wire, mime)):
                    result = api.complete(body, preserve_tool_arguments=True)
                self.assertEqual(result.message, msg)
                validator = MagicMock()
                with self.assertRaises(client.ProtocolError):
                    client.prepare_tool_calls(result, {"lookup": validator})
                validator.assert_not_called()
                with self.assertRaises(client.ProtocolError):
                    client.append_tool_results([], result, feedback)
                self.assertEqual(client.append_tool_errors([], result, feedback),
                                 [msg] + [dict(role="function", name=k, content=feedback[k]) if legacy else
                                          dict(role="tool", tool_call_id=k, content=feedback[k]) for k in ids])
                for bad in ({}, dict(feedback, wrong="x")):
                    with self.assertRaises(client.ProtocolError):
                        client.append_tool_errors([], result, bad)
            self.assertEqual(client.read_sse_chunks([sse[:7], sse[7:]], preserve_tool_arguments=True).message, msg)
            with self.assertRaises(client.ProtocolError):
                client.read_sse_chunks([sse.split(b"data: [DONE]")[0]], preserve_tool_arguments=True)
            truncated = client.read_json(io.BytesIO(json.dumps(whole(msg, "length")).encode()))
            with self.assertRaises(client.ProtocolError):
                client.append_tool_errors([], truncated, feedback)

    def test_wire_only_arguments_still_require_text_and_a_valid_terminal(self):
        args = dict(name="lookup", arguments='{"a":1,"a":2}')
        msg = dict(role="assistant", content=None, function_call=args)
        wrapper = whole(msg, "function_call")
        wrapper["choices"].append(dict(index=1, message=dict(role="assistant", content="ok"),
                                       finish_reason="stop"))
        multi = client.read_json(io.BytesIO(json.dumps(wrapper).encode()), preserve_tool_arguments=True)
        self.assertEqual(multi.select(0, preserve_tool_arguments=True).message, msg)
        self.assertEqual(multi.select(1).message["content"], "ok")
        with self.assertRaises(client.ProtocolError):
            multi.select(0)
        for invalid, finish in ((dict(msg, refusal="no"), "function_call"), (msg, "tool_calls"),
                                (dict(msg, function_call=dict(args, arguments=None)), "function_call")):
            with self.assertRaises(client.ProtocolError):
                client.read_json(io.BytesIO(json.dumps(whole(invalid, finish)).encode()), preserve_tool_arguments=True)

    def test_unknown_tools_and_arguments_rejected_before_dispatch(self):
        with self.assertRaises(client.ProtocolError):
            client.prepare_tool_calls(completion(), {})
        with self.assertRaises(client.ProtocolError):
            client.prepare_tool_calls(completion(), {"lookup": lambda a: False})
        message = deepcopy(MESSAGE)
        message["tool_calls"][0]["function"]["arguments"] = '{"key":"unknown"}'
        with self.assertRaises(client.ProtocolError):
            client.prepare_tool_calls(completion(message), {"lookup": demo.validate_lookup})
        message["tool_calls"][0]["function"]["arguments"] = '{"n":9007199254740993}'
        plans = client.prepare_tool_calls(completion(message), {"lookup": lambda a: None})
        self.assertEqual(plans[0].arguments["n"], 9007199254740993)

    def test_exact_tool_data_remains_bound_to_completed_response(self):
        from decimal import Decimal
        message = deepcopy(MESSAGE)
        arguments = '{"n":1e999,"tiny":1e-400,"fraction":0.30000000000000001}'
        message["tool_calls"][0]["function"]["arguments"] = arguments
        result = completion(message)
        plans = client.prepare_tool_calls(result, {"lookup": lambda a: None})
        self.assertEqual(result.message["tool_calls"][0]["function"]["arguments"], arguments)
        self.assertEqual(plans[0].arguments, dict(n=Decimal('1e999'),
            tiny=Decimal('1e-400'), fraction=Decimal('0.30000000000000001')))

    def test_fresh_request_credentials_and_stable_session(self):
        history = [{"role": "user", "content": "你好"}]
        tools = [deepcopy(demo.TOOL)]
        first = client.make_request(history, tools, session_id="a" * 64)
        second = client.make_request(history, tools, session_id="a" * 64)
        self.assertEqual(first["session_id"], second["session_id"])
        for key in ("request_id", "cancel_token"):
            self.assertNotEqual(first[key], second[key])
        history[0]["content"] = "changed"
        tools[0]["function"]["name"] = "changed"
        self.assertEqual(first["messages"][0]["content"], "你好")
        self.assertEqual(first["tools"][0]["function"]["name"], "lookup")

    def test_stored_completion_reads_once_and_checks_the_original_turn(self):
        body = dict(model="qwen3.8-flash-next", store=True, stream=True,
                    request_id="request-1", tools=deepcopy(LOOKUP_TOOLS))
        api = client.ChatClient("http://localhost:18096/v1", api_key="fixture")
        api.opener = MagicMock()
        def read(value, options=body, *, mime="application/json", status=200):
            api.opener.reset_mock()
            api.opener.open.return_value = Response(json.dumps(value).encode(), mime, status)
            try:
                return api.stored_completion("request-1", options)
            finally:
                api.opener.open.assert_called_once()
                sent = api.opener.open.call_args.args[0]
                self.assertEqual(sent.get_method(), "GET")
                self.assertEqual(sent.full_url, "http://localhost:18096/v1/chat/completions/request-1")
                self.assertIsNone(sent.data)
                self.assertEqual(sent.get_header("Authorization"), "Bearer fixture")
        self.assertEqual(read(whole()).message, MESSAGE)
        self.assertEqual(read(whole(), dict(body, cancel_token="a"*64)).message, MESSAGE)
        for patch in (dict(id="other"), dict(model="other"), dict(usage=None),
                      dict(choices=[]), dict(object="chat.completion.chunk")):
            with self.assertRaises(client.ProtocolError):
                read(dict(whole(), **patch))
        for patch in (dict(n=2), dict(tools=[]), dict(tool_choice="none"),
                      dict(include_reasoning=False)):
            with self.assertRaises(client.ProtocolError):
                read(whole(), dict(body, **patch))
        for response in (dict(mime="text/event-stream"), dict(status=206)):
            with self.assertRaises(client.ProtocolError):
                read(whole(), **response)
        api.opener.reset_mock()
        for ident in ("", "a/b", "a?b", "a\n", "a"*129, None):
            with self.assertRaises(client.ProtocolError):
                api.stored_completion(ident, dict(model=body["model"], store=True))
        for patch in (dict(store=False), dict(request_id="wrong"), dict(parse_response=None),
                      dict(parse_response=False, tool_choice="auto")):
            with self.assertRaises(client.ProtocolError):
                api.stored_completion("request-1", dict(body, **patch))
        api.opener.open.assert_not_called()

    def test_raw_output_keeps_tool_markup_and_refuses_parsed_fields(self):
        api = client.ChatClient("https://q4t.invalid/v1")
        text = "<think>分析</think><tool_call>lookup</tool_call>"
        reply = whole(dict(role="assistant", content=text), "stop")
        request = dict(model=reply["model"], prompt="  raw\n", store=True)
        raw = client.make_request([dict(role="user", content="q")], LOOKUP_TOOLS,
                                  parse_response=False, stream=False)
        self.assertNotIn("tool_choice", raw)
        self.assertNotIn("parallel_tool_calls", raw)
        for body in (request, dict(request, parse_response=False), raw):
            value = dict(reply, id=body.get("request_id", "request-1"))
            with patch.object(api, "_open", return_value=Response(json.dumps(value).encode(), "application/json")) as send:
                self.assertEqual(api.complete(body).message, value["choices"][0]["message"])
                self.assertEqual(json.loads(send.call_args.args[0].data), body)
            for patch_fields in (dict(refusal="no"), dict(reasoning="r"), dict(reasoning_content="r"),
                                 dict(tool_calls=[CALL]), dict(function_call=CALL["function"])):
                finish = next((k for k in ("tool_calls", "function_call") if k in patch_fields), "stop")
                bad = whole(dict(role="assistant", content=None, **patch_fields), finish, value["id"])
                if finish == "tool_calls":
                    result = client.read_json(io.BytesIO(json.dumps(bad).encode()))
                    with self.assertRaises(client.ProtocolError):
                        client.validate_tool_selection(body, result)
                with patch.object(api, "_open", return_value=Response(json.dumps(bad).encode(), "application/json")):
                    with self.assertRaises(client.ProtocolError):
                        api.complete(body)
        with patch.object(api, "_open") as send:
            for change in (dict(prompt=""), dict(prompt=None), dict(messages=None), dict(tools=None),
                           dict(parse_response=True), dict(tool_choice=None), dict(include_reasoning=False)):
                with self.assertRaises(client.ProtocolError):
                    api.complete(dict(request, **change))
            send.assert_not_called()

    def test_model_identity_required_before_a_stored_write(self):
        api = client.ChatClient("https://q4t.invalid/v1")
        with patch.object(api, "_open") as send:
            for body in (dict(prompt="q"), dict(messages=[dict(role="user", content="q")],
                                                parse_response=False)):
                for streaming in (False, True):
                    for fields in ({}, dict(model=None), dict(model=""), dict(model="a b")):
                        with self.assertRaisesRegex(client.ProtocolError, "model identifier"):
                            api.complete(dict(body, store=True, stream=streaming, **fields))
            send.assert_not_called()

    def test_raw_stream_keeps_empty_reasoning_presence(self):
        for key in ("reasoning", "reasoning_content"):
            for value in ("", None):
                wire = stream([{key: value}, {"content": "ok"}], finish="stop")
                result = client.read_sse(io.BytesIO(wire))
                if value is None:
                    self.assertNotIn(key, result.message)
                    client.validate_tool_selection(dict(prompt="q"), result)
                else:
                    self.assertEqual(result.message[key], "")
                    with self.assertRaises(client.ProtocolError):
                        client.validate_tool_selection(dict(prompt="q"), result)

    def test_transport_single_post_and_matching_identity(self):
        request = client.make_request([{"role": "user", "content": "q"}], [])
        for base in ("http://localhost:18096", "http://localhost:18096/v1/"):
            api = client.ChatClient(base)
            api.opener = MagicMock()
            api.opener.open.return_value = Response(stream(
                [{"content": "answer"}], finish="stop", identifier=request["request_id"]))
            result = api.complete(request)
            self.assertEqual(result.message["content"], "answer")
            api.opener.open.assert_called_once()
            sent = api.opener.open.call_args.args[0]
            self.assertEqual(sent.full_url, "http://localhost:18096/v1/chat/completions")
            self.assertEqual(json.loads(sent.data), request)
        for base in ("file:///tmp/socket", "http://x/v1/chat/completions",
                     "http://user:secret@x", "http://x?route=other"):
            with self.assertRaises(client.ProtocolError):
                client.ChatClient(base)
        self.assertEqual(client.ChatClient("http://v1").base, "http://v1/v1")

    def test_choice_count_defaults_do_not_accept_boolean_or_falsey_counts(self):
        api = client.ChatClient("http://localhost")
        body = dict(model="qwen3.8-flash-next", messages=[dict(role="user", content="q")],
                    tools=LOOKUP_TOOLS)
        for count in (0, False, True, "", [], {}, "1", 1.01, 2):
            wire = Response(json.dumps(whole()).encode(), "application/json")
            with self.subTest(n=count), patch.object(api, "_post", return_value=wire), \
                    self.assertRaisesRegex(client.ProtocolError, "choice count"):
                api.complete(dict(body, n=count))
        for change in ({}, {"n": None}, {"n": 1}, {"n": 1.0}):
            wire = Response(json.dumps(whole()).encode(), "application/json")
            with self.subTest(**change), patch.object(api, "_post", return_value=wire):
                self.assertEqual(api.complete(dict(body, **change)).id, "request-1")

    def test_invalid_request_credentials_never_reach_transport(self):
        api = client.ChatClient("http://localhost")
        pair = dict(request_id="ok_7", cancel_token="a" * 64)
        for fields in (dict(request_id="ok"), dict(cancel_token="0" * 64),
                       dict(request_id=None, cancel_token=None),
                       *(dict(pair, request_id=v) for v in
                         ("", "x" * 129, "id\n", "cmpl-auto-x", "chatcmpl-auto-x", True)),
                       *(dict(pair, cancel_token=v) for v in ("a" * 63, "A" * 64, None))):
            for mode in (False, True):
                body = dict(messages=[dict(role="user", content="q")], stream=mode, **fields)
                with self.subTest(stream=mode, fields=fields), patch.object(api, "_post") as post:
                    with self.assertRaisesRegex(client.ProtocolError, "cancellation credentials"):
                        api.complete(body)
                    with self.assertRaisesRegex(client.ProtocolError, "cancellation credentials"):
                        api.preflight(body)
                    post.assert_not_called()

    def test_native_request_deadline_and_smaller_client_budget(self):
        messages = [dict(role="user", content="q")]
        body = dict(model="qwen3.8-flash-next", messages=messages, tools=LOOKUP_TOOLS)
        self.assertEqual(client.make_request(messages, [])["request_timeout_ms"], 120000)
        for value in (1, 1.0, 1200001, 10800000, Decimal("108e5")):
            item = client.make_request(messages, [], timeout_ms=value)
            self.assertEqual(item["request_timeout_ms"], value)
            for limit in (None, 3, 10810):
                api = client.ChatClient("http://localhost", timeout=limit)
                api.opener = MagicMock()
                api.opener.open.return_value = Response(json.dumps(whole()).encode(), "application/json")
                api.complete(dict(body, request_timeout_ms=value))
                args, kwargs = api.opener.open.call_args
                self.assertEqual(json.loads(args[0].data)["request_timeout_ms"], value)
                self.assertEqual(kwargs["timeout"], min(limit or 10810, int(value) / 1000 + 10))
        api = client.ChatClient("http://localhost")
        with patch.object(api, "_post") as post:
            for value in (None, False, True, -1, 0, 1.5, "1", [], {}, 10800001,
                          Decimal("1.0000000000000001"), Decimal("NaN"), float("inf")):
                with self.subTest(value=value):
                    with self.assertRaises(client.ProtocolError):
                        client.make_request(messages, [], timeout_ms=value)
                    for send in (api.complete, api.preflight):
                        with self.assertRaisesRegex(client.ProtocolError, "invalid request deadline"):
                            send(dict(body, request_timeout_ms=value))
            with self.assertRaisesRegex(client.ProtocolError, "stream_options"):
                api.preflight(dict(body, stream=False, stream_options={}))
            post.assert_not_called()
        with self.assertRaises(client.ProtocolError):
            client.ChatClient("http://localhost", timeout=10811)

    def test_capture_cannot_rebind_the_submitted_request(self):
        for stream_mode in (False, True):
            for key, mismatch in (("n", 2), ("request_id", "other"), ("model", "other")):
                with self.subTest(stream=stream_mode, key=key):
                    body = client.make_request([{"role": "user", "content": "q"}], LOOKUP_TOOLS,
                                               stream=stream_mode)
                    body.update(n=1, request_id="request-1")
                    raw = (stream(tool_deltas()) if stream_mode
                           else json.dumps(whole()).encode())
                    mime = "text/event-stream" if stream_mode else "application/json"
                    api = client.ChatClient("http://localhost")
                    api.opener = MagicMock()
                    api.opener.open.return_value = Response(raw, mime)
                    correct = body[key]
                    body[key] = mismatch
                    with self.assertRaises(client.ProtocolError):
                        api.complete(body, sink=lambda _: body.update({key: correct}))
                    api.opener.open.assert_called_once()
                    self.assertEqual(json.loads(api.opener.open.call_args.args[0].data)[key],
                                     mismatch)

    def test_explicit_parallel_functions_use_ids_for_every_call(self):
        api = client.ChatClient("http://localhost")
        for streaming in (False, True):
            base = dict(model="qwen3.8-flash-next", messages=[dict(role="user", content="q")],
                        functions=[dict(name="lookup")], stream=streaming)
            enabled = dict(base, parallel_tool_calls=True)
            named = dict(enabled, function_call=dict(name="lookup"))

            def read(body, calls):
                if calls:
                    finish = "tool_calls"
                    message = dict(tool_calls=calls)
                    delta = dict(tool_calls=[dict(call, index=i) for i, call in enumerate(calls)])
                else:
                    finish = "function_call"
                    message = delta = dict(function_call=CALL["function"])
                if streaming:
                    wire = Response(stream([delta], finish=finish), "text/event-stream")
                else:
                    whole_message = dict(role="assistant", content=None, **message)
                    wire = Response(json.dumps(whole(whole_message, finish)).encode(), "application/json")
                with patch.object(api, "_post", return_value=wire):
                    return api.complete(body)

            calls = [CALL, dict(CALL, id="second")]
            result = read(enabled, calls)
            history = client.append_tool_results([], result, {"second": "B", "call-0": "A"})
            self.assertEqual(history[-2:], [dict(role="tool", tool_call_id="call-0", content="A"),
                                           dict(role="tool", tool_call_id="second", content="B")])
            self.assertEqual(read(named, [CALL]).finish_reason, "tool_calls")
            for controls in (base, dict(base, parallel_tool_calls=False)):
                self.assertEqual(read(controls, []).finish_reason, "function_call")
                with self.assertRaises(client.ProtocolError):
                    read(controls, [CALL])
            for controls in (named, dict(enabled, function_call="none"),
                             dict(enabled, parallel_tool_calls=None), dict(enabled, tools=[])):
                with self.assertRaises(client.ProtocolError):
                    read(controls, calls)
            with self.assertRaises(client.ProtocolError):
                read(enabled, [])

    def test_selection_snapshot_cannot_be_widened_by_capture(self):
        api = client.ChatClient("http://localhost")
        blocked = dict(type="function", function=dict(name="other"))
        for change in ("name", "allowed", "parallel", "dialect"):
            body = dict(model="qwen3.8-flash-next", messages=[dict(role="user", content="q")],
                        tools=deepcopy(LOOKUP_TOOLS + [blocked]))
            response = whole()
            if change == "name":
                body["tool_choice"] = deepcopy(blocked)
            elif change == "allowed":
                body["tool_choice"] = dict(type="allowed_tools",
                    allowed_tools=dict(mode="required", tools=[deepcopy(blocked)]))
            elif change == "parallel":
                body["parallel_tool_calls"] = False
                response["choices"][0]["message"]["tool_calls"].append(dict(CALL, id="b"))
            else:
                del body["tools"]
                body["functions"] = [dict(name="lookup")]

            def widen(_):
                if change == "name":
                    body["tool_choice"]["function"]["name"] = "lookup"
                elif change == "allowed":
                    body["tool_choice"]["allowed_tools"]["tools"].extend(LOOKUP_TOOLS)
                else:
                    body.clear()
                    body["tools"] = LOOKUP_TOOLS

            wire = Response(json.dumps(response).encode(), "application/json")
            with self.subTest(change=change), patch.object(api, "_post", return_value=wire), \
                    self.assertRaises(client.ProtocolError):
                api.complete(body, sink=widen)

    def test_offline_raw_text_obeys_tool_controls_even_without_calls(self):
        answer = completion(dict(role="assistant", content="plain"), "stop")
        messages = [dict(role="user", content="q")]
        for base in (dict(parse_response=False), dict(parse_response=False, messages=messages)):
            client.validate_tool_selection(dict(base, tools=LOOKUP_TOOLS), answer)
            for extra in (dict(tool_choice="auto"), dict(parallel_tool_calls=False),
                          dict(functions=[dict(name="lookup")]),
                          dict(tools=[dict(type="function", function=dict(name="lookup", strict=True))]),
                          dict(tools=[dict(type="custom", custom=dict(name="read"))])):
                with self.assertRaises(client.ProtocolError):
                    client.validate_tool_selection(dict(base, **extra), answer)
        client.validate_tool_selection(dict(prompt="q"), answer)
        with self.assertRaises(client.ProtocolError):
            client.validate_tool_selection(dict(prompt="q", tools=LOOKUP_TOOLS), answer)

    def test_tool_controls_checked_before_submission_lookup_or_dispatch(self):
        api = client.ChatClient("https://q4t.invalid/v1")
        api.opener = MagicMock()
        fn = LOOKUP_TOOLS[0]
        other = dict(type="custom", custom=dict(name="lookup"))
        rich = dict(type="function", function=dict(name="lookup", description="read"))
        old = dict(role="assistant", function_call=dict(name="old", arguments="{}"))
        base = dict(model="qwen3.8-flash-next", messages=[
            old, dict(role="function", name="old", content=None),
            dict(role="user", content="q")], tools=[fn], store=True)
        reply = completion()
        for patch in (
                dict(tool_choice=None), dict(tools=None, functions=[]),
                dict(tools=None, functions=[fn["function"]], function_call=rich["function"]),
                dict(tool_choice=rich), dict(tool_choice=dict(fn, custom=other["custom"])),
                dict(tool_choice=dict(type="allowed_tools", allowed_tools=dict(
                    mode="auto", tools=[rich]))),
                dict(tool_choice=dict(type="allowed_tools", allowed_tools=dict(
                    mode="auto", tools=[fn], extra=None))),
                dict(tools=[fn, other]), dict(tools=[dict(fn, extra=None)]),
                dict(tools=[dict(fn, function=dict(name="lookup", strict=1))]),
                dict(tools=[dict(fn, function=dict(name="lookup", parameters=None))]),
                dict(tools=[dict(type="function", function=dict(name=f"f{i}")) for i in range(129)])):
            body = dict(base, **patch)
            with self.subTest(patch=patch):
                with self.assertRaises(client.ProtocolError):
                    client.validate_tool_selection(body, reply)
                with self.assertRaises(client.ProtocolError):
                    api.complete(body)
                with self.assertRaises(client.ProtocolError):
                    api.create_stored_completion(body, **self.creation_options())
                with self.assertRaises(client.ProtocolError):
                    api.recover_stored_completion(body, **self.creation_options())
                with self.assertRaises(client.ProtocolError):
                    api.stored_completion("request-1", body)
        api.opener.open.assert_not_called()

    def test_tool_compilation_and_legacy_selection_follow_this_turn(self):
        fn = LOOKUP_TOOLS[0]
        tools = [fn, dict(type="function", function=dict(name="查资料"))]
        reply = completion()
        client.validate_tool_selection(dict(tools=tools), reply)
        final = completion(dict(role="assistant", content="done"), "stop")
        empty = dict(type="allowed_tools", allowed_tools=dict(mode="auto", tools=[]))
        for choice in ("none", empty):
            client.validate_tool_selection(dict(tools=tools, tool_choice=choice), final)
        for controls in (dict(tool_choice=fn), dict(parallel_tool_calls=False),
                         dict(response_format=dict(type="json_object")), dict(tool_choice="required")):
            with self.assertRaisesRegex(client.ProtocolError, "constrained"):
                client.validate_tool_selection(dict(tools=tools, **controls), reply)
        legacy = dict(functions=[fn["function"]], tools=None, tool_choice=None)
        old = completion(dict(role="assistant", content=None, function_call=CALL["function"]),
                         "function_call")
        client.validate_tool_selection(legacy, old)
        client.validate_tool_selection(dict(legacy, parallel_tool_calls=True), reply)
        with self.assertRaises(client.ProtocolError):
            client.validate_tool_selection(legacy, reply)

    def test_tool_authority_checks_all_choices_and_keeps_nonexecuting_terminals(self):
        controls = dict(tools=LOOKUP_TOOLS, tool_choice="required")
        reply = completion()
        client.validate_tool_selection(controls, reply)
        for reason, msg in (("stop", dict(role="assistant", content=None, refusal="denied")),
                            ("content_filter", dict(role="assistant", content="")),
                            ("length", MESSAGE)):
            client.validate_tool_selection(controls, completion(msg, reason))
        for request in ({}, {"tools": []}, dict(controls, tool_choice="none"),
                        dict(tools=[dict(type="custom", custom=dict(name="lookup"))])):
            with self.assertRaises(client.ProtocolError):
                client.validate_tool_selection(request, reply)
        final = completion(dict(role="assistant", content="text"), "stop")
        batch = client.MultiCompletion(reply.id, reply.model, [vars(reply), vars(final)], USAGE)
        with self.assertRaisesRegex(client.ProtocolError, "missing required tool call"):
            client.validate_tool_selection(controls, batch)

    def test_structured_receipt_does_not_trust_a_reused_schema_or_partial_json(self):
        body = client.make_request([{"role": "user", "content": "q"}], [])
        schema = dict(type="object", properties={"answer": {"type": "number"}},
                      required=["answer"], additionalProperties=False)
        body["response_format"] = dict(type="json_schema", json_schema=dict(
            name="test", schema={"$defs": {"a/b~": schema}, "$ref": "#/%24defs/a~1b~0"}))
        api = client.ChatClient("http://localhost")
        api.opener = MagicMock()
        api.opener.open.return_value = Response(stream(
            [{"content": "{}"}], finish="stop", identifier=body["request_id"]))
        with self.assertRaisesRegex(client.ProtocolError, "fields do not match"):
            api.complete(body, sink=lambda _: schema["required"].clear())
        api.opener.open.assert_called_once()
        self.assertEqual(schema["required"], [])

    def test_structured_value_contract_matches_node(self):
        fixture = Path(__file__).resolve().parents[2] / "tests/fixtures/chat_schema_values.json"
        for name, rule, valid, invalid in json.loads(fixture.read_bytes()):
            schema = {"type": "object", "properties": {"v": rule}, "required": ["v"],
                      "$defs": {"a/b~": {"type": "number", "minimum": 2}}}
            request = dict(response_format=dict(type="json_schema", json_schema=dict(schema=schema)))
            for value in valid + invalid:
                with self.subTest(rule=name, value=value):
                    raw = '{"v":' + value + '}'
                    answer = completion(dict(role="assistant", content=raw), "stop")
                    if value in valid:
                        client.validate_structured_receipt(request, answer)
                        self.assertEqual(answer.message["content"], raw)
                    else:
                        with self.assertRaises(client.ProtocolError):
                            client.validate_structured_receipt(request, answer)

    def test_schema_hostname_unicode_15_1_before_dispatch(self):
        for fmt, prefix in (("hostname", ""), ("email", "a@")):
            rule = dict(type="string", format=fmt)
            schema = dict(type="object", properties=dict(value=rule), required=["value"])
            spec = dict(name="lookup", parameters=schema, strict=True)
            request = dict(tools=[dict(type="function", function=spec)])
            for name in ("xn--8g0n", "xn--zy0n", "xn--0y0n", "xn--pkf", "xn--4dbc26018c"):
                raw = json.dumps(dict(value=prefix + name))
                call = dict(CALL, function=dict(name="lookup", arguments=raw))
                answer = completion(dict(role="assistant", content=None, tool_calls=[call]))
                with self.subTest(fmt=fmt, label=name):
                    if name in ("xn--8g0n", "xn--zy0n"):
                        client.validate_tool_selection(request, answer)
                    else:
                        with self.assertRaisesRegex(client.ProtocolError, "arguments do not match"):
                            client.validate_tool_selection(request, answer)

    def test_schema_formats_before_tool_dispatch(self):
        folder = Path(__file__).resolve().parents[2] / "tests/fixtures/schema_formats"
        for entry in json.loads((folder / "identity.json").read_bytes())["files"]:
            if entry["file"] == "LICENSE":
                continue
            for group in json.loads((folder / entry["file"]).read_bytes()):
                rule = dict(type="string", format=group["schema"]["format"])
                schema = dict(type="object", properties=dict(value=rule), required=["value"])
                spec = dict(name="lookup", parameters=schema, strict=True)
                request = dict(tools=[dict(type="function", function=spec)])
                for case in group["tests"]:
                    if not isinstance(case["data"], str):
                        continue
                    raw = json.dumps(dict(value=case["data"]))
                    call = dict(CALL, function=dict(name="lookup", arguments=raw))
                    answer = completion(dict(role="assistant", content=None, tool_calls=[call]))
                    with self.subTest(fmt=rule["format"], case=case["description"]):
                        if case["valid"]:
                            client.validate_tool_selection(request, answer)
                        else:
                            with self.assertRaisesRegex(client.ProtocolError, "arguments do not match"):
                                client.validate_tool_selection(request, answer, preserve_tool_arguments=True)

    def test_declared_arguments_are_checked_before_selection_and_error_feedback(self):
        schema = dict(type="object", properties={"key": {"const": "different"}}, required=["key"])
        for legacy in (True, False):
            fn = dict(name="lookup", strict=True, parameters=schema)
            body = (dict(functions=[fn]) if legacy else
                    dict(tools=[dict(type="function", function=fn)]))
            answer = (completion(dict(role="assistant", content=None, function_call=CALL["function"]),
                                 "function_call") if legacy else completion())
            for preserve in (True, False):
                with self.assertRaisesRegex(client.ProtocolError, "arguments do not match"):
                    client.validate_tool_selection(body, answer, preserve_tool_arguments=preserve)
            fn["strict"] = False
            client.validate_tool_selection(body, answer)
            fn["strict"] = True
            del fn["parameters"]
            with self.assertRaises(client.ProtocolError):
                client.validate_tool_selection(body, answer)

    def test_schema_frozen_while_receiving_function_arguments(self):
        req = client.make_request([dict(role="user", content="read")], deepcopy(LOOKUP_TOOLS))
        schema = dict(type="object", properties={"key": {"enum": ["other"]}})
        req["tools"][0]["function"].update(strict=True, parameters=schema)
        api = client.ChatClient("http://localhost")
        raw = stream(tool_deltas(), identifier=req["request_id"])
        with patch.object(api, "_post", return_value=Response(raw)), self.assertRaises(client.ProtocolError):
            api.complete(req, sink=lambda _: schema["properties"].clear())
        self.assertEqual(schema["properties"], {})

    def test_structured_receipt_preserves_non_answers_and_exact_json(self):
        request = dict(response_format=dict(type="json_object"))
        def check(content, finish="stop", **other):
            value = whole(dict(role="assistant", content=content, **other), finish)
            result = client.read_json(io.BytesIO(json.dumps(value).encode()))
            client.validate_structured_receipt(request, result)
            self.assertEqual(result.message["content"], content)
        check('{"a":1e400,"n":9007199254740993}')
        check('{"a":', "length")
        check(None, refusal="no")
        check(None, tool_calls=[CALL], finish="tool_calls")
        for invalid in (None, '[]', '1e400', '{}{}', '{"a":true,"\\u0061":2}',
                        '{"a":"\\ud800"}', '{"a":' + '[' * 64 + ']' * 64 + '}'):
            with self.subTest(content=invalid), self.assertRaises(client.ProtocolError):
                check(invalid)
        with self.assertRaises(client.ProtocolError):
            check("not JSON", refusal="no")

    def test_capture_can_reuse_the_original_request_dict(self):
        body = client.make_request([{"role": "user", "content": "q"}], LOOKUP_TOOLS)
        api = client.ChatClient("http://localhost")
        api.opener = MagicMock()
        api.opener.open.return_value = Response(stream(tool_deltas(), identifier=body["request_id"]))
        result = api.complete(body, sink=lambda _: body.clear())
        self.assertEqual(result.finish_reason, "tool_calls")
        self.assertFalse(body)
        api.opener.open.assert_called_once()

    def test_transport_failures_do_not_retry(self):
        request = client.make_request([{"role": "user", "content": "q"}], [])
        for response in (Response(b"error", "text/html"),
                         Response(stream(tool_deltas())),
                         urllib.error.HTTPError("http://localhost", 409, "busy",
                                               {}, io.BytesIO(b'{"error":"busy"}'))):
            api = client.ChatClient("http://localhost")
            api.opener = MagicMock()
            if isinstance(response, Exception):
                api.opener.open.side_effect = response
            else:
                api.opener.open.return_value = response
            with self.assertRaises((client.ProtocolError, client.RemoteError)):
                api.complete(request)
            api.opener.open.assert_called_once()

    def test_explicit_cancel_uses_original_credentials(self):
        request = client.make_request([{"role": "user", "content": "q"}], [])
        api = client.ChatClient("http://localhost")
        api.opener = MagicMock()
        reply = Response(b'{"cancel_requested":true}', "application/json; charset=UTF-8", 202)
        reply.headers["X-Request-Id"] = "trace-not-the-cancel-target"
        api.opener.open.return_value = reply
        self.assertEqual(api.cancel(request), {"cancel_requested": True})
        api.opener.open.assert_called_once()
        sent = api.opener.open.call_args.args[0]
        self.assertEqual(sent.full_url, "http://localhost/v1/requests/cancel")
        self.assertEqual(json.loads(sent.data), {key: request[key] for key in
                                              ("request_id", "cancel_token")})

    def test_cancel_rejects_unbound_receipts_and_never_retries(self):
        api = client.ChatClient("http://localhost")
        request = dict(request_id="a" * 128, cancel_token="a" * 64)
        good = b'{"cancel_requested":true}'
        invalid = [b'{"status":"cancelling"}', b'{"cancel_requested":false}',
                   b'{"cancel_requested":1}', b'{"cancel_requested":true,"error":null}',
                   b'{"cancel_requested":false,"cancel_requested":true}',
                   b'{"cancel_requested":true,"request_id":"other"}',
                   b'{"error":{"message":"failed"}}', b'null', good + b' ' * 65536]
        for reply in [Response(good, "text/html", 202), Response(good, "application/json", 200),
                      *(Response(value, "application/json", 202) for value in invalid)]:
            with self.subTest(reply=reply.getvalue()[:64]):
                api.opener = MagicMock()
                api.opener.open.return_value = reply
                with self.assertRaises(client.ProtocolError):
                    api.cancel(request)
                api.opener.open.assert_called_once()

    def test_cancel_checks_credentials_before_sending(self):
        api = client.ChatClient("http://localhost")
        api.opener = MagicMock()
        request = dict(request_id="a", cancel_token="0" * 64)
        for invalid in [None, {}, dict(request, cancel_token="A" * 64),
                        dict(request, cancel_token="0" * 63), dict(request, cancel_token=True),
                        *(dict(request, request_id=v) for v in
                          ("", 1, "a.", "a" * 129, "cmpl-auto-1", "chatcmpl-auto-2"))]:
            with self.assertRaises(client.ProtocolError):
                api.cancel(invalid)
        api.opener.open.assert_not_called()

    def test_capability_identity_and_feature_gate(self):
        caps = capabilities()
        self.assertEqual(client.validate_capabilities(caps, caps["model"],
            protocol_sha256="a" * 64, template_sha256="b" * 64), caps)
        for section, key, value in (("chat", "tool_calls", False),
                ("tools", "parallel_tool_calls", [1]),
                ("template", "reference_sha256", "bad")):
            changed = deepcopy(caps)
            changed[section][key] = value
            with self.assertRaises(client.ProtocolError):
                client.validate_capabilities(changed, caps["model"])
        with self.assertRaises(client.ProtocolError):
            client.validate_capabilities(caps, caps["model"], protocol_sha256="f" * 64)
        with self.assertRaises(client.ProtocolError):
            client.validate_capabilities(caps, "another-model")

    def test_capability_discovery_is_one_get(self):
        api = client.ChatClient("http://localhost:18096")
        api.opener = MagicMock()
        api.opener.open.return_value = Response(json.dumps(capabilities()).encode(),
                                                "application/json")
        self.assertEqual(api.capabilities(), capabilities())
        api.opener.open.assert_called_once()
        request = api.opener.open.call_args.args[0]
        self.assertEqual(request.method, "GET")
        self.assertIsNone(request.data)
        self.assertEqual(request.full_url, "http://localhost:18096/v1/capabilities")

    def test_capabilities_require_a_declared_alias_and_v4_refusal_contract(self):
        caps = capabilities()
        caps["model_aliases"] = ["project/voice", "中文", "a\"b\\c", "a" * 256]
        caps["template"]["message_profile"] = "qwen3.8-openai-v4"
        caps["chat"]["refusal_output"] = dict(profile="q4t-refusal-v1",
                                               chat_json=True, chat_sse=True)
        for name in [caps["model"], *caps["model_aliases"]]:
            self.assertEqual(client.validate_capabilities(caps, name), caps)
        for aliases in (None, "project/voice", {}, ["project/voice"] * 2,
                        [caps["model"]], ["a b"], ["a\x7f"], [42], [""],
                        ["界" * 86], [str(i) for i in range(33)]):
            with self.subTest(aliases=aliases), self.assertRaises(client.ProtocolError):
                client.validate_capabilities(dict(caps, model_aliases=aliases), caps["model"])
        for name in ("voice", "project%2Fvoice", "qwen3-asr-0.6b"):
            with self.assertRaises(client.ProtocolError):
                client.validate_capabilities(caps, name)
        for key, value in (("chat_json", 1), ("chat_sse", False), ("profile", "unknown")):
            bad = deepcopy(caps)
            bad["chat"]["refusal_output"][key] = value
            with self.assertRaises(client.ProtocolError):
                client.validate_capabilities(bad, "project/voice")

    def test_capability_size_only_extends_for_encoded_aliases(self):
        caps = dict(capabilities(), payload="x" * 64000)
        caps["model_aliases"] = ['"' * 255 + chr(65 + i) for i in range(32)]
        raw = client.dump_json(caps).encode()
        self.assertGreater(len(raw), 65536)
        self.assertEqual(client.read_capabilities(io.BytesIO(raw), caps["model_aliases"][0]), caps)
        for bad in (raw + b' ' * 6000, client.dump_json(dict(capabilities(),
                    payload="x" * 65536)).encode()):
            with self.assertRaisesRegex(client.ProtocolError, "oversized"):
                client.read_capabilities(io.BytesIO(bad), caps["model"])

    def test_capability_superset_preserves_auto_client(self):
        caps = capabilities()
        caps["tools"]["tool_choice"] = ["auto", "none", "required", "named"]
        caps["tools"]["parallel_tool_calls"] = [True, False]
        self.assertEqual(client.validate_capabilities(caps, caps["model"]), caps)
        for key, value in (("tool_choice", ["required"]),
                           ("tool_choice", ["auto", 1]),
                           ("parallel_tool_calls", [False]),
                           ("parallel_tool_calls", [True, 0])):
            changed = deepcopy(caps)
            changed["tools"][key] = value
            with self.assertRaises(client.ProtocolError):
                client.validate_capabilities(changed, caps["model"])

    def test_capability_failure_does_not_fallback_or_generate(self):
        for response in (Response(b"x" * 65537, "application/json"),
                         Response(b"{}", "text/html"),
                         urllib.error.HTTPError("http://localhost", 404, "missing",
                                               {}, io.BytesIO(b"missing"))):
            api = client.ChatClient("http://localhost")
            api.opener = MagicMock()
            if isinstance(response, Exception):
                api.opener.open.side_effect = response
            else:
                api.opener.open.return_value = response
            with self.assertRaises((client.ProtocolError, client.RemoteError)):
                api.capabilities()
            api.opener.open.assert_called_once()


class DemoContracts(unittest.TestCase):
    def setUp(self):
        network = patch("urllib.request.OpenerDirector.open",
                        side_effect=AssertionError("network forbidden"))
        network.start()
        self.addCleanup(network.stop)
        root = Path(os.environ.get("Q4T_TEST_OUTPUT_DIR",
                                   demo.ROOT / "build/agent-tool-client-contracts"))
        root.mkdir(parents=True, exist_ok=True)
        temporary = tempfile.TemporaryDirectory(dir=root)
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.directory = self.root / ".q4t-work/demo"
        self.patch = patch.object(demo, "ROOT", self.root)
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def test_tool_round_trip_preserves_history_and_no_replay(self):
        requests = []
        def complete(body, sink):
            requests.append(deepcopy(body))
            sink(b"recorded response")
            message = MESSAGE if len(requests) == 1 else dict(
                role="assistant", content="831907")
            return completion(message, "tool_calls" if len(requests) == 1 else "stop",
                              body["request_id"])
        api = MagicMock()
        api.complete.side_effect = complete
        api.capabilities.return_value = capabilities()
        with patch.object(demo, "ChatClient", return_value=api):
            answer = demo.run(self.directory, "http://localhost:18096",
                              session_cache=True, max_tokens=256)
            with self.assertRaises(FileExistsError):
                demo.run(self.directory, "http://localhost:18096")
        self.assertEqual(answer, "831907")
        self.assertEqual(len(requests), 2)
        self.assertEqual([r["max_tokens"] for r in requests], [256, 256])
        self.assertEqual(requests[0]["session_id"], requests[1]["session_id"])
        self.assertNotEqual(requests[0]["cancel_token"], requests[1]["cancel_token"])
        self.assertEqual(requests[1]["messages"][-2], MESSAGE)
        self.assertEqual(requests[1]["messages"][-1]["tool_call_id"], "call-0")
        self.assertTrue((self.directory / "completed.json").is_file())
        for path in self.directory.iterdir():
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_partial_stream_never_reaches_tool_plan(self):
        api = MagicMock()
        api.capabilities.return_value = capabilities()
        def fail(body, sink):
            raw = stream(tool_deltas(), identifier=body["request_id"])
            return client.read_sse(io.BytesIO(raw[:-20]), sink=sink)
        api.complete.side_effect = fail
        with patch.object(demo, "ChatClient", return_value=api):
            with self.assertRaises(client.ProtocolError):
                demo.run(self.directory, "http://localhost:18096")
        self.assertFalse(list(self.directory.glob("*-plan.json")))
        self.assertFalse(list(self.directory.glob("*-history.json")))
        self.assertTrue((self.directory / "failed.json").is_file())
        api.complete.assert_called_once()

    def test_reject_invalid_batch_or_last_round_before_any_tool(self):
        message = deepcopy(MESSAGE)
        second = deepcopy(CALL)
        second.update(id="call-1")
        second["function"]["name"] = "unregistered"
        message["tool_calls"].append(second)
        for name, result, rounds in (("unknown", completion(message), 4),
                                      ("budget", completion(), 1)):
            directory = self.directory / name
            api = MagicMock()
            api.capabilities.return_value = capabilities()
            api.complete.return_value = result
            with patch.object(demo, "ChatClient", return_value=api):
                with self.assertRaises(client.ProtocolError):
                    demo.run(directory, "http://localhost:18096", max_rounds=rounds)
            self.assertFalse(list(directory.glob("*-tool-*-started.json")))
            self.assertFalse(list(directory.glob("*-history.json")))
            self.assertFalse((directory / "completed.json").exists())


if __name__ == "__main__":
    unittest.main()

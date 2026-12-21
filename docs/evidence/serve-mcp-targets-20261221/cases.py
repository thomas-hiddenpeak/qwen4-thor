"""Inert MCP target strings and public listing schemas. No network use."""
import json


def targets():
    base = "https://example.invalid"
    maximum = base + "/" + "x" * (8191 - len(base))
    name = ".".join(["x" * 63] * 3 + ["y" * 61])
    for valid, urls in (
            (True, [base, "HTTP://Docs.Example./mcp?x=1#f", base + "?x=/a", base + "#a",
                    base + "/@/a%20b", "http://a", "https://a1-b.c:1", "https://a:65535/",
                    base + ":000443", base + ":" + "0" * 4400 + "80", "https://[::1]",
                    "HtTp://[2001:db8::1]:9999/?x", "http://[::ffff:192.0.2.1]", "http://192.0.2.1",
                    "http://" + name, "http://" + "x" * 63, maximum]),
            (False, ["no-url", "/mcp", "ftp://example.invalid", "http:", "https:////", "http://",
                     "https://?a", "https://:1234", "http://.", "http://.a", "http://a..b",
                     "http://a..", "http://a-.b", "http://a.-b", "http://exa_mple.invalid",
                     "http://x@example.invalid", "http://a%20b", "https://a:", base + ":0",
                     base + ":65536", base + ":-1", base + ":+1", base + ":123x",
                     base + ":" + "9" * 50, "http://a:1:2", "http://::1", "http://[::1",
                     "http://[a]", "http://[192.0.2.1]", "http://[::1]:", "http://[::1]a",
                     "http://[fe80::1%25eth0]", "http://a\\b", base + "/a b", base + "/\t",
                     base + "/\n", base + "/\x7f", base + "/图", " https://a", maximum + "y",
                     "http://" + name + "x", "http://" + "x" * 64])):
        for i, url in enumerate(urls):
            yield f"url/{valid}/{i}", valid, dict(server_url=url)
    for valid, identifiers in (
            (True, ["connector_dropbox", "connector_gmail", "connector_googlecalendar",
                    "connector_googledrive", "connector_microsoftteams", "connector_outlookcalendar",
                    "connector_outlookemail", "connector_sharepoint"]), (False, ["unknown", "Gmail"])):
        for key in identifiers:
            yield key, valid, dict(connector_id=key)
    for count in (1, 128, 129):
        yield "tunnel/" + str(count), count <= 128, dict(tunnel_id="é" * count)


def parameters():
    for valid, nodes in (
            (True, [{}, {"properties": {}}, {"additionalProperties": False},
                    {"properties": {"x": True, "y": False}},
                    {"properties": {"n": {"type": "number", "minimum": 0.1}}},
                    {"properties": {"a": {"type": "array", "items": {"type": "string"}}}},
                    {"properties": {"a": {"$ref": "#/$defs/ok"}}, "$defs": {"ok": {"type": "integer"}}},
                    {"properties": {"x": {"anyOf": [{"type": "boolean"}, {"type": "null"}]}}},
                    {"properties": {"x": {"pattern": "["}}}]),
            (False, [{"properties": True}, {"properties": [1]}, {"properties": {"x": 0}},
                     {"required": "n"}, {"required": ["n", "n"]}, {"additionalProperties": "bad"},
                     {"properties": {"x": {"type": "no-type"}}}, {"properties": {"x": {"multipleOf": 0}}},
                     {"properties": {"x": {"$ref": "#/$defs/unknown"}}}, {"properties": {"x": {"anyOf": []}}},
                     {"properties": {"x": {"enum": []}}}, {"properties": {"x": {"minimum": "1"}}},
                     {"properties": {"x": {"minLength": -1}}}])):
        for i, node in enumerate(nodes):
            yield f"schema/{valid}/{i}", valid, dict(type="object", **node)


def cases():
    mcp = dict(type="mcp", server_label="docs")
    server = dict(mcp, server_url="https://example.invalid/mcp")
    lookup = dict(mcp, name="lookup")
    good = dict(name="lookup", input_schema={"type": "object"})
    catalog = dict(type="mcp_list_tools", server_label="docs", id="listing", tools=[good])
    user = dict(role="user", content="test")

    def update(tool):
        return dict(type="additional_tools", role="developer", tools=[tool])

    def request(tool, items, choice=lookup):
        return dict(tools=[tool], input=[*items, user], tool_choice=choice)

    for key, valid, target in targets():
        yield key, valid, request(dict(mcp, **target), [catalog])
    for key, valid, schema in parameters():
        yield key, valid, request(server, [dict(catalog, tools=[dict(good, input_schema=schema)])])
    bad = dict(good, name="write", input_schema=dict(type="object", properties=True))
    both = dict(catalog, tools=[good, bad])
    yield "excluded", True, request(dict(server, allowed_tools=["lookup"]), [both])
    yield "not-selected", False, request(server, [both])
    yield "old", True, request(server, [dict(both, id="old"), catalog])
    yield "latest", False, request(server, [catalog, dict(both, id="new")])
    yield "indirect", False, request(dict(server, allowed_callers=["programmatic"]), [both], "none")
    yield "none", False, request(server, [both], "none")
    yield "history-ok", True, request(dict(type="function", name="fn"), [update(server), catalog])
    yield "history-bad", False, request(server, [update(dict(server, server_url="broken")), catalog])
    yield "history-schema", False, request(server, [update(server), both])
    for length in (0, 32768, 32769):
        yield "description/" + str(length), length <= 32768, request(
            dict(server, server_description="é" * length), [catalog])
    for key in ("always", "never"):
        for i, (valid, names) in enumerate((
                (True, []), (True, ["lookup"] * 256), (True, ["é" * 128]),
                (False, [""]), (False, ["é" * 129]), (False, ["lookup"] * 257))):
            policy = {key: dict(tool_names=names)}
            yield f"approval/{key}/{i}", valid, request(dict(server, require_approval=policy), [catalog])
    yield "approval-history", False, request(server, [
        update(dict(server, require_approval=dict(never=dict(tool_names=[""])))), catalog])


if __name__ == "__main__":
    for _, _, value in cases():
        print(json.dumps(value, separators=(",", ":")))

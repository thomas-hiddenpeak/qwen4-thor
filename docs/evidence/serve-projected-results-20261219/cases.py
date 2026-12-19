"""Use the actual oldest-first read view for each replay."""
def initial():
    def call(key):
        return dict(type="function_call", name="read", arguments="{}",
                    call_id=key, id="fc_" + key)

    def result(key, value):
        return dict(type="function_call_output", id="out_" + key,
                    call_id=key, output=value)
    return [call("release"), call("tests"), result("release", "794"),
            result("tests", [dict(type="input_text", text="ok")])]


def cases(data):
    a, b, x, y = data
    u, v = [dict((k, value) for k, value in row.items() if k != "call_id")
            for row in (x, y)]
    yield "explicit", data
    yield "omitted", [a, b, u, v]
    yield "null", [a, b, dict(u, call_id=None), dict(v, call_id=None)]
    yield "reversed", [a, b, v, u]
    yield "first", [a, b, u, y]
    yield "last", [a, b, x, v]
    yield "nullable", [a, b, dict(u, status=None, name=None, namespace=None), v]
    yield "default", [a, b, {k: value for k, value in u.items() if k != "status"}, v]
    yield "new_unique", [a, dict(u, id="only_one")]
    yield "new_ambiguous", [a, b, dict(u, id="other"), dict(v, id="next")]
    yield "missing_ids", [a, b, dict(u, id=None), dict(v, id=None)]
    yield "repeated", [a, b, u, u]
    yield "malformed_id", [a, b, dict(u, id="out/a"), v]
    yield "text", [a, b, dict(u, output="795"), v]
    yield "parts", [a, b, u, dict(v, output=[dict(type="input_text", text="changed")])]
    yield "explicit_text", [a, b, dict(x, output="795"), y]
    yield "rebound", [a, b, dict(x, call_id=y["call_id"]), dict(y, call_id=x["call_id"])]
    yield "kind", [a, b, dict(x, type="custom_tool_call_output"), y]
    yield "selector", [a, b, dict(u, name="read"), v]
    yield "wrong_target", [a, b, dict(u, call_id="missing"), v]
    yield "empty_target", [a, b, dict(u, call_id=""), v]
    yield "malformed_target", [a, b, dict(u, call_id=False), v]

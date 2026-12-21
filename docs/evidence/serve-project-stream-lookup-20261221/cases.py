"""Faults inserted in the recorded release answer before a clean EOF."""
import json


def cases():
    diagnostic = dict(message="private notice", code="lookup_refused", param="key")
    for cut in (0, 5, 9):
        def emit(payload, name=""):
            header = "event: " + name + "\r\n" if name else ""
            return header + "data: " + json.dumps(payload) + "\r\n\r\n"

        nested = dict(error=diagnostic)
        typed = dict(type="error", sequence_number=cut, **diagnostic)
        for kind, wire in [
            ("unnamed", emit(nested)),
            ("message", emit(nested, "message")),
            ("named", emit(nested, "error")),
            ("typed", emit(typed, "error")),
            ("missing", emit(dict(error=dict(code="lookup_refused")))),
            ("mixed", emit(dict(typed, **nested), "error")),
            ("after_done", "data: [DONE]\n\n" + emit(nested)),
        ]:
            yield f"{cut}/{kind}", wire
    yield "0/http", None
    yield "0/lost", None
    yield "5/subscriber", emit(dict(typed, sequence_number=4), "error")
    yield "9/clean", ""

"""Compare live request limits with compact, prompt and archive readers."""
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.serve_protocol.check_contract import Validator


def cases():
    tool = dict(type="file_search", vector_store_ids=["vs_x"], max_num_results=51)
    add = dict(type="additional_tools", role="developer", tools=[tool])
    search = dict(type="tool_search_call", call_id="s", arguments={})
    out = dict(type="tool_search_output", call_id="s", tools=[tool])
    for items in ([add], [search, out]):
        template = dict(api="realtime", request=dict(input=items), variables={})
        samples = dict(prompt_create=dict(definition=template),
                       prompt_append=dict(definition=template, expected_revision=1),
                       prompt_version=dict(id="pmpt_example", object="prompt.version",
                                           version="1", created_at=1, definition=template),
                       conversation_items_create=dict(items=items),
                       conversation_create=dict(items=items))
        for prefix in ("", "agent_history_"):
            for key in ("response_create", "input_tokens_request", "response_compact"):
                samples[prefix + key] = dict(model="base", input=items)
        yield items[-1]["type"], samples


if __name__ == "__main__":
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "docs"
    app = "serve-application-v1.schema.json"
    defs = json.loads((folder / app).read_bytes())["$defs"]
    components = json.loads((folder / "serve-openapi-bundle-v1.json").read_bytes())["components"]
    decisions = {}
    for tag, samples in cases():
        for name, obj in samples.items():
            a = Validator({"$defs": defs, "$ref": "#/$defs/" + name})
            b = Validator({"components": components,
                           "$ref": "#/components/schemas/" + app + "/$defs/" + name})
            decisions[tag + "/" + name] = [a.is_valid(obj), b.is_valid(obj)]
    print(json.dumps(decisions, indent=2))

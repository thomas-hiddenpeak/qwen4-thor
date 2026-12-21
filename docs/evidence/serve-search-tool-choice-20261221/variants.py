"""Check list members using the direct selector shape of the same route."""
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent


def cases():
    for kind, typo in (("web_search", "web_search_2025_08_25"),
                       ("web_search_preview", "web_search_preview_2025_03_10"),
                       ("file_search", "file_search_2026_01_01")):
        tool = dict(type=kind)
        if kind == "file_search":
            tool["vector_store_ids"] = ["vs_docs"]
        for mode in ("auto", "required"):
            for name, expected, selected in (("valid", True, kind), ("typo", False, typo)):
                choice = dict(type="allowed_tools", mode=mode, tools=[dict(type=selected)])
                yield f"{kind}/{mode}/{name}", expected, dict(input="read", tools=[tool], tool_choice=choice)


if __name__ == "__main__":
    replay = runpy.run_path(str(HERE / "replay.py"))
    result = {key: {n: validator.is_valid(obj) for n, _, obj in cases()}
              for key, validator in replay["validators"]()}
    print(json.dumps(result, indent=2))

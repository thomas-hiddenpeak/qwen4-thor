"""Native file-search declaration limits, without opening any vector store."""
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent


def cases():
    ref = dict(type="file_search")
    stores = ["vs_" + str(i) for i in range(17)]
    for name, ok, settings in (
            ("none", True, dict(vector_store_ids=[])),
            ("prefix", False, dict(vector_store_ids=["docs"])),
            ("invalid", False, dict(vector_store_ids=["vs_x\n"])),
            ("duplicate", False, dict(vector_store_ids=["vs_a", "vs_a"])),
            ("length", True, dict(vector_store_ids=["vs_" + "x"*125])),
            ("too-long", False, dict(vector_store_ids=["vs_" + "x"*126])),
            ("full", True, dict(vector_store_ids=stores[:16])),
            ("too-many", False, dict(vector_store_ids=stores)),
            ("zero", False, dict(max_num_results=0)),
            ("one", True, dict(max_num_results=1)),
            ("fraction", False, dict(max_num_results=2.5)),
            ("fifty", True, dict(max_num_results=50)),
            ("more", False, dict(max_num_results=51)),
            ("threshold", True, dict(ranking_options=dict(score_threshold=1))),
            ("threshold-high", False, dict(ranking_options=dict(score_threshold=1.1))),
            ("threshold-low", False, dict(ranking_options=dict(score_threshold=-0.1)))):
        tool = dict(ref, vector_store_ids=["vs_docs"])
        tool.update(settings)
        yield "initial/" + name, ok, dict(input="read", tools=[tool], tool_choice=ref)
        update = dict(type="additional_tools", role="developer", tools=[tool])
        yield "history/" + name, ok, dict(input=[update], tool_choice=ref)


if __name__ == "__main__":
    replay = runpy.run_path(str(HERE / "replay.py"))
    result = {key: {n: validator.is_valid(obj) for n, _, obj in cases()}
              for key, validator in replay["validators"]()}
    print(json.dumps(result, indent=2))

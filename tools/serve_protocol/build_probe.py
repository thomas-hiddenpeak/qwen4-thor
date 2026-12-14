"""Build a CPU-only production semantics probe; no test/model side effects."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[2]
SERVER_SOURCES = (
    "chat_audio_inputs", "chat_audio_output", "chat_contract",
    "chat_plan", "chat_prompt", "chat_response_parser",
    "chat_storage_options", "chat_template", "chat_tool_history",
    "completion_plan", "custom_tools", "file_fetch_policy",
    "file_input", "http_response", "input_contract",
    "legacy_tools", "mcp_content", "media_admission",
    "moderation", "output_constraints", "output_schema",
    "prediction", "prompt_cache_policy", "reasoning_options",
    "sampling", "schema_decimal", "schema_graph",
    "speech_request", "text_stop", "thinking_budget",
    "web_search_contract",
)
SOURCES = ["tools/serve_protocol/contract_probe.cpp", "src/io/json.cpp",
           "src/trace/sha256.cpp", "src/vision/media_plan.cpp",
           *(f"src/server/{name}.cpp" for name in SERVER_SOURCES)]


def build_probe(output, generated=None):
    """Build the production request path without linking model or CUDA code."""
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    if generated is None:
        subprocess.run(["cmake", "-P", ROOT / "cmake/ChatProtocolIdentity.cmake"],
                       cwd=output, check=True, timeout=60)
        generated = output / "generated"
    else:
        generated = Path(generated).resolve()
    binary = output / "contract_probe"
    command = ["g++-14", "-std=c++23", "-Wall", "-Wextra", "-Werror", "-pthread",
        "-ffunction-sections", "-fdata-sections", "-Wl,--gc-sections",
        "-Iinclude", "-I" + str(generated), *SOURCES, "-o", str(binary)]
    metadata = dict(argv=command, sources={p: hashlib.sha256((ROOT/p).read_bytes()).hexdigest()
                                         for p in SOURCES},
        protocol_header_sha256=hashlib.sha256((generated/
            "q4t/server/chat_protocol_identity.h").read_bytes()).hexdigest())
    (output / "build-command.json").write_text(json.dumps(metadata, indent=2)+"\n")
    run = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=240)
    (output / "build.log").write_text(run.stdout+run.stderr)
    if run.returncode or run.stderr:
        raise RuntimeError("probe build diagnostics: " + run.stderr[-3000:])
    (output / "build-result.json").write_text(json.dumps(dict(passed=True,
        binary_sha256=hashlib.sha256(binary.read_bytes()).hexdigest(),
        scope="CPU-only shared production semantics; no tokenizer, model or CUDA"), indent=2)+"\n")
    return binary


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--output", type=Path, required=True)
    ap.add_argument("--generated", type=Path,
                    help="Reuse explicit production headers instead of generating them from this checkout")
    args = ap.parse_args()
    build_probe(args.output, args.generated)

"""Compare one seeded Chat completion across full, cold and restored prefill."""
import argparse
import hashlib
import json
from pathlib import Path


def completion(path):
    if path.stat().st_size > 1 << 20:
        raise ValueError(f"{path} exceeds the probe response limit")
    data = [line[5:].lstrip(" ") for line in path.read_text().splitlines()
            if line.startswith("data:")]
    if data.count("[DONE]") != 1 or data[-1] != "[DONE]":
        raise ValueError(f"{path} has an incomplete stream")
    frames = [json.loads(line) for line in data[:-1]]
    if not frames or any("error" in frame for frame in frames):
        raise ValueError(f"{path} has no completed response")
    ids = {frame["id"] for frame in frames}
    if len(ids) != 1 or not all(isinstance(i, str) and i for i in ids):
        raise ValueError(f"{path} mixes response IDs")
    choices = [frame["choices"] for frame in frames if frame["choices"]]
    if (not choices or
            any(len(row) != 1 or row[0]["index"] != 0 for row in choices)):
        raise ValueError(f"{path} must contain a single generated choice")
    finishes = [row[0]["finish_reason"] for row in choices
                if row[0].get("finish_reason") is not None]
    if finishes != ["stop"] or choices[-1][0].get("finish_reason") != "stop":
        raise ValueError(f"{path} did not finish its choice")
    tokens = [token for row in choices
              for token in ((row[0].get("logprobs") or {}).get("content") or [])]
    if not tokens or any(not token.get("top_logprobs") for token in tokens):
        raise ValueError(f"{path} lacks per-token alternative probabilities")
    usage = [frame["usage"] for frame in frames if frame.get("usage") is not None]
    if len(usage) != 1 or type(usage[0].get("prompt_tokens")) is not int:
        raise ValueError(f"{path} lacks a unique prompt-token count")
    prompt = usage[0]["prompt_tokens"]
    cached = (usage[0].get("prompt_tokens_details") or {}).get("cached_tokens", 0)
    if type(cached) is not int or not 0 <= cached <= prompt:
        raise ValueError(f"{path} has invalid cached-token usage")
    normalized = json.dumps(choices, sort_keys=True, separators=(",", ":"),
                            ensure_ascii=False, allow_nan=False).encode()
    return ids.pop(), prompt, cached, len(tokens), hashlib.sha256(normalized).hexdigest()


def compare(full, cold, warm):
    runs = [completion(path) for path in (full, cold, warm)]
    ids, prompts, cached, token_counts, digests = zip(*runs, strict=True)
    if len(set(ids)) != 3:
        raise ValueError("three distinct completions are required")
    if (len(set(prompts)) != 1 or cached[:2] != (0, 0) or
            not 0 < cached[2] < prompts[0]):
        raise ValueError("only the warm prompt should report a partial cache hit")
    if len(set(digests)) != 1:
        raise ValueError("streamed choices or log probabilities differ across cache paths")
    return dict(prompt_tokens=prompts[0], restored_tokens=cached[2],
                probability_rows=token_counts[0], choices_sha256=digests[0])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("full", "cold", "warm"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    print(json.dumps(compare(args.full, args.cold, args.warm), sort_keys=True))

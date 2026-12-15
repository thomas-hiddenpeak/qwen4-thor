"""Validate the pinned official schema and the two byte-identical Chat declarations."""
from hashlib import sha256
import json
from pathlib import Path
import sys
from jsonschema import Draft202012Validator
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cases import cases


def validator(path, route):
    doc = json.loads(path.read_bytes())
    schema = doc["paths"][route]["post"]["requestBody"]["content"]["application/json"]["schema"]
    return Draft202012Validator(dict(components=doc["components"], allOf=[schema]))


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def schema_result(official, primary, fallback):
    hashes = {k:digest(p) for k,p in (("official",official), ("primary",primary), ("fallback",fallback))}
    assert hashes["primary"] == hashes["fallback"]
    assert hashes["official"] == "718389d43b97973b8687134f17e5d4c502660538cb8207bf0617288f20819057"
    origin = validator(official, "/chat/completions")
    packaged = validator(primary, "/v1/chat/completions")
    rows = {}
    for key, body in cases().items():
        rows[key] = [origin.is_valid(body), packaged.is_valid(body)]
    return dict(schemas=hashes, results=rows)


if __name__ == "__main__":
    print(json.dumps(schema_result(*map(Path, sys.argv[1:])), indent=2))

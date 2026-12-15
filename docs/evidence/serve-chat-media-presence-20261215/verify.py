"""Check the six captured Chat request bodies against both package declarations."""
import argparse
import csv
import gzip
import hashlib
import io
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
REG = HERE.parent / "serve-guardian-readers-20261215/registration"
sys.path.insert(0, str(HERE))
from cases import FIELDS, cases

SDK = ("python-2.8.1", "python-2.33.0", "python-3.42.1", "python-3.55.1",
       "node-6.34.0", "node-7.47.0")


def read(path):
    return json.loads(path.read_bytes())


def exact(value):
    return json.dumps(value, sort_keys=True, allow_nan=False)


def verify(official=None, sdks=None):
    requests = cases()
    assert len(requests) == 120 and len(set(FIELDS)) == 26
    bundle = ROOT / "docs/serve-openapi-bundle-v1.json"
    packages = read(REG / "packages.json")
    observed = read(HERE / "schemas.json")
    pins = observed["schemas"]
    assert pins["official"] == read(REG / "method-surface.json")["official_method_sources"]["official"]
    assert set(packages) == {"primary", "fallback"}
    for role, package in packages.items():
        assert pins[role] == package["openapi_sha256"] == hashlib.sha256(bundle.read_bytes()).hexdigest()
    assert set(observed["results"]) == set(requests)
    if official:
        from schema import schema_result
        assert observed == schema_result(official, bundle, bundle)
    captures = json.loads(gzip.decompress((HERE / "capture.json.gz").read_bytes()))
    assert set(captures) == set(SDK)
    assert all(set(items) == set(requests) for items in captures.values())
    if sdks:
        from capture import capture
        assert exact(captures) == exact(capture(sdks))

    result = io.StringIO()
    table = csv.writer(result, lineterminator="\n")
    table.writerow(["history", "case", "reference_schema", "bundled_schema", *SDK])
    for key, request in requests.items():
        group, column = key.split("/")
        valid = not column.startswith("invalid-")
        reference = valid or key == "file/invalid-missing"
        assert exact(observed["results"][key]) == exact([reference, valid])
        transport = []
        for sdk in SDK:
            record = captures[sdk][key]
            extra = ["moderation"] if sdk.startswith("python-2.") and "moderation" in request else []
            assert record["extra"] == extra and exact(record["body"]) == exact(request)
            transport.append("extra_body.moderation" if extra else "direct")
        table.writerow([group, column, str(reference).lower(), str(valid).lower(), *transport])
    return result.getvalue()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--official", type=Path)
    parser.add_argument("--sdks", type=Path)
    options = parser.parse_args()
    assert verify(options.official, options.sdks).encode() == (HERE / "matrix.csv").read_bytes()
    print("Verified 720 serialized Chat bodies, 112 valid forms and 8 control cases across six SDKs.")

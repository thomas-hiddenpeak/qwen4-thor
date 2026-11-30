"""Check captured SDK JSON responses against a local OpenAPI document."""
import argparse
from copy import deepcopy
import json
from pathlib import Path
from urllib.parse import quote, urlencode

from jsonschema import Draft202012Validator
from referencing import Registry
from referencing.jsonschema import DRAFT202012

from .render_sdk_matrix import CATALOG, HYPHENATED_RETENTION_CLIENTS, VERSIONS


_DOCUMENT = "urn:q4t:captured-response-contract"
TRANSLATION_JSON = {"json": "CreateTranslationResponseJson",
                    "verbose_json": "CreateTranslationResponseVerboseJson"}
RESPONSE_RESOURCES = {("POST", "/responses"), ("GET", "/responses/{response_id}"),
                      ("POST", "/responses/{response_id}/cancel")}
_BATCH_PATH = "/vector_stores/{vector_store_id}/file_batches"
_BATCH_OPERATIONS = {("POST", _BATCH_PATH), ("GET", _BATCH_PATH + "/{batch_id}"),
                     ("POST", _BATCH_PATH + "/{batch_id}/cancel")}
_BATCH_SDK_MAX = {"python": (3, 55, 1), "node": (7, 47, 0)}
_BATCH_SDK_HEADERS = {f"{lang}-{ver}": ("js" if lang == "node" else lang, ver)
                      for lang, ver in VERSIONS if tuple(map(int, ver.split("."))) <= _BATCH_SDK_MAX[lang]}


def _pointer(*keys):
    return "/" + "/".join(quote(key.replace("~", "~0").replace("/", "~1"), safe="~")
                          for key in keys)


class JsonResponseContract:
    def __init__(self, document, catalog):
        self.document = document
        self.catalog = catalog
        self.registry = Registry().with_resource(_DOCUMENT, DRAFT202012.create_resource(document))
        self.validators = {}
        self.legacy_retention_contracts = {}
        self.sdk_batch_contract = None

    def check_sdk(self, wire, body, *, client):
        """Validate the negotiated response view, preserving the original wire and OpenAPI document."""
        if wire["status"] != 200:
            return self.check(wire, body, client=client)
        operation = self._operation(wire, client)
        if operation in _BATCH_OPERATIONS and client in _BATCH_SDK_HEADERS:
            if (wire.get("sdk_language"), wire.get("sdk_version")) != _BATCH_SDK_HEADERS[client]:
                raise ValueError("Missing negotiated vector batch SDK identity")
            if self.sdk_batch_contract is None:
                components = self.document["components"]
                schemas = components["schemas"]
                name = "VectorStoreFileBatchObject"
                schema = deepcopy(schemas[name])
                kind = schema["properties"]["object"]
                if kind["enum"] != ["vector_store.file_batch"]:
                    raise ValueError("Unrecognized upstream vector batch discriminator")
                kind["enum"] = ["vector_store.files_batch"]
                updated = dict(components, schemas={**schemas, name: schema})
                self.sdk_batch_contract = JsonResponseContract(dict(self.document, components=updated), self.catalog)
            method, route, _ = self.sdk_batch_contract.check(wire, body, client=client)
            return method, route, "sdk_vector_batch"
        if operation is None or client not in HYPHENATED_RETENTION_CLIENTS:
            return self.check(wire, body, client=client)
        method, route = operation
        path, _, selector = route.partition("?")
        if (method, path) not in RESPONSE_RESOURCES or selector not in ("", "beta=true"):
            return self.check(wire, body, client=client)
        components = self.document.get("components", {})
        schemas = components.get("schemas", {})
        name = "BetaModelResponseProperties" if selector else "ModelResponseProperties"
        if name not in schemas:
            return self.check(wire, body, client=client)
        if name not in self.legacy_retention_contracts:
            properties = deepcopy(schemas[name])
            variants = properties["properties"]["prompt_cache_retention"]["anyOf"]
            string, = (part for part in variants if part.get("type") == "string")
            if string["enum"] != ["in_memory", "24h"]:
                raise ValueError("Unrecognized OpenAPI prompt cache retention enum")
            string["enum"] = ["in-memory", "24h"]
            updated = dict(components, schemas={**schemas, name: properties})
            self.legacy_retention_contracts[name] = JsonResponseContract(
                dict(self.document, components=updated), self.catalog)
        method, route, _ = self.legacy_retention_contracts[name].check(wire, body, client=client)
        return method, route, "sdk_retention"

    def _validator(self, route, method, status, translation_format):
        paths = self.document["paths"]
        # The upstream snapshot declares separate Responses operations for
        # ?beta=true. The served OpenAPI bundle groups them under one path.
        base = route.partition("?")[0]
        for path in (route, "/v1" + route, base, "/v1" + base):
            if path in paths:
                break
        verb = method.lower()
        if verb not in paths.get(path, {}):
            raise ValueError(f"Missing operation for {method} {route}")
        responses = paths[path][verb]["responses"]
        key = next((key for key in (str(status), f"{status // 100}XX") if key in responses), None)
        if key is None and status >= 400 and "default" in responses:
            key = "default"
        if key is not None:
            pointer = _pointer("paths", path, verb, "responses", key)
            response = responses[key]
            references = set()
            while "$ref" in response:
                ref = response["$ref"]
                if not ref.startswith("#/"):
                    raise ValueError(f"Expected a local response reference for {method} {path}")
                if ref in references:
                    raise ValueError(f"Circular response reference for {method} {path}")
                references.add(ref)
                pointer = ref[1:]
                response = self.registry.resolver(_DOCUMENT).lookup(ref).contents
            media = response.get("content", {}).get("application/json", {})
            if "schema" not in media:
                raise ValueError(f"No JSON response schema for {method} {path} {status}")
            pointer += _pointer("content", "application/json", "schema")
            source = "default" if key == "default" else "operation"
            if translation_format is not None:
                # Both branches accept a verbose object. The multipart request
                # identifies the branch without modifying the upstream schema.
                variants = media["schema"].get("oneOf")
                refs = [{"$ref": "#/components/schemas/" + name} for name in TRANSLATION_JSON.values()]
                if (set(media["schema"]) != {"oneOf"} or not isinstance(variants, list) or
                        len(variants) != len(refs) or any(ref not in variants for ref in refs)):
                    raise ValueError("Unrecognized translation response union")
                selected = {"$ref": "#/components/schemas/" + TRANSLATION_JSON[translation_format]}
                pointer += _pointer("oneOf", str(variants.index(selected)))
                source = "request_" + translation_format
        elif status >= 400 and "ErrorResponse" in self.document.get("components", {}).get("schemas", {}):
            pointer = _pointer("components", "schemas", "ErrorResponse")
            source = "common_error"
        else:
            raise ValueError(f"No declared JSON response for {method} {path} {status}")
        validator = Draft202012Validator({"$ref": _DOCUMENT + "#" + pointer},
                                         registry=self.registry,
                                         format_checker=Draft202012Validator.FORMAT_CHECKER)
        return source, validator

    def _operation(self, wire, client):
        query = wire.get("query")
        if isinstance(query, list):
            if not all(isinstance(pair, (list, tuple)) and len(pair) == 2
                       and all(isinstance(value, str) for value in pair) for pair in query):
                raise ValueError("Expected ordered string pairs for the captured query")
            wire = dict(wire, query=urlencode([tuple(pair) for pair in query]))
        elif "query" in wire and not isinstance(query, str):
            raise ValueError("Expected a query string or ordered string pairs")
        return self.catalog.match(wire, client=client)

    def check(self, wire, body, *, client=None, translation_form=None):
        """Return the operation and schema source, or raise with a field and request ID."""
        status = wire["status"]
        if type(status) is not int or not 100 <= status <= 599:
            raise ValueError("Invalid captured HTTP status")
        operation = self._operation(wire, client)
        if operation is None:
            raise ValueError(f"Missing selector query for {wire['method']} {wire['path']}")
        method, route = operation
        translation_format = None
        if translation_form is not None:
            if operation != ("POST", "/audio/translations") or not isinstance(translation_form, dict):
                raise ValueError("Expected the captured audio translation form")
            if status == 200:
                translation_format = translation_form.get("response_format", "json")
                if not isinstance(translation_format, str) or translation_format not in TRANSLATION_JSON:
                    raise ValueError("Expected a JSON translation response format")
        key = method, route, status, translation_format
        if key not in self.validators:
            self.validators[key] = self._validator(route, method, status, translation_format)
        source, validator = self.validators[key]
        error = next(validator.iter_errors(body), None)
        if error is not None:
            field = ".".join(map(str, error.absolute_path)) or "<root>"
            raise ValueError(f"{method} {route} HTTP {status}, request {wire.get('trace')}: "
                             f"{field} failed {error.validator}")
        return method, route, source


def main():
    from .sdk_business_evidence import Catalog

    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--openapi", type=Path, required=True)
    ap.add_argument("--capture", type=Path, required=True, help="File containing captured HTTP rows")
    ap.add_argument("--rows-key", help="Top-level member holding the rows or a single exchange")
    ap.add_argument("--body-key", required=True, help="Field containing the decoded response JSON")
    ap.add_argument("--translation-form-key", help="Field containing the captured audio translation form fields")
    args = ap.parse_args()
    audit = JsonResponseContract(json.loads(args.openapi.read_bytes()),
                                 Catalog(json.loads(CATALOG.read_bytes())["rows"]))
    rows = json.loads(args.capture.read_bytes())
    if args.rows_key is not None:
        rows = rows[args.rows_key]
        if isinstance(rows, dict):
            rows = [rows]
    if not isinstance(rows, list) or not rows:
        raise ValueError("Expected a nonempty array of captured responses")
    seen, counts = set(), {}
    for row in rows:
        trace = row.get("trace")
        if not isinstance(trace, str) or not trace or trace in seen:
            raise ValueError("Missing or repeated captured request ID")
        seen.add(trace)
        form = row[args.translation_form_key] if args.translation_form_key is not None else None
        if args.translation_form_key is not None and not isinstance(form, dict):
            raise ValueError("Expected captured multipart form fields")
        method, route, source = audit.check(row, row[args.body_key], translation_form=form)
        label = f"{method} {route} {row['status']} {source}"
        counts[label] = counts.get(label, 0) + 1
    print(json.dumps(dict(requests=len(rows), responses=counts), indent=2))


if __name__ == "__main__":
    main()

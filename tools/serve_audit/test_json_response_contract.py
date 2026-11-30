import json
from pathlib import Path
import unittest

from .json_response_contract import JsonResponseContract
from .sdk_business_evidence import Catalog


ROOT = Path(__file__).resolve().parents[2]
ROUTE = "/agents/environments/{environment_id}/files"
CAPTURE = ROOT/"docs/evidence/serve-environment-file-pages-20261129/cpu-requests.json"


class NegotiatedRetention(unittest.TestCase):
    def test_only_the_versioned_response_read_changes_enum(self):
        route = '/responses/{response_id}'
        params = {'anyOf': [{'type': 'string', 'enum': ['in_memory', '24h']}, {'type': 'null'}]}
        resource = {'type': 'object', 'properties': {'prompt_cache_retention': params, 'id': {'type': 'string'}},
                    'required': ['id']}
        reply = {'200': {'content': {'application/json': {'schema': {
            '$ref': '#/components/schemas/ModelResponseProperties'}}}}}
        document = {'paths': {route: {'get': {'responses': reply}}, '/responses': {'post': {'responses': reply}}},
                    'components': {'schemas': {'ModelResponseProperties': resource}}}
        audit = JsonResponseContract(document, Catalog([('GET', route), ('POST', '/responses')]))
        path = ROOT/'docs/evidence/serve-project-review-sdk-20261130/first-device-requests.jsonl'
        wire = json.loads(path.read_bytes().splitlines()[2])['wire']
        body = wire['reply']
        for client in ('python-2.8.1', 'node-6.34.0'):
            self.assertEqual(audit.check_sdk(wire, body, client=client), ('GET', route, 'sdk_retention'))
            for value in ('24h', None):
                audit.check_sdk(wire, dict(body, prompt_cache_retention=value), client=client)
            with self.assertRaisesRegex(ValueError, 'retention failed'):
                audit.check_sdk(wire, dict(body, prompt_cache_retention='in_memory'), client=client)
            with self.assertRaisesRegex(ValueError, 'id failed'):
                audit.check_sdk(wire, dict(body, id=42), client=client)
            with self.assertRaisesRegex(ValueError, 'retention failed'):
                audit.check_sdk(dict(wire, method='POST', path='/v1/responses'), body, client=client)
        for client in ('python-2.33.0', 'python-3.42.1', 'python-3.55.1', 'node-7.47.0'):
            with self.assertRaisesRegex(ValueError, 'retention failed'):
                audit.check_sdk(wire, body, client=client)
            audit.check_sdk(wire, dict(body, prompt_cache_retention='in_memory'), client=client)
        with self.assertRaisesRegex(ValueError, 'retention failed'):
            audit.check(wire, body)
        self.assertEqual(params['anyOf'][0]['enum'], ['in_memory', '24h'])
        self.assertEqual(body['prompt_cache_retention'], 'in-memory')


class JsonReplies(unittest.TestCase):
    def setUp(self):
        self.schema = json.loads((ROOT/"docs/serve-openapi-bundle-v1.json").read_bytes())
        self.catalog = Catalog([["GET", ROUTE]])
        self.audit = JsonResponseContract(self.schema, self.catalog)
        self.rows = json.loads(CAPTURE.read_bytes())["python-3.55.1"]

    def test_real_workspace_pages_and_errors(self):
        for row in self.rows:
            method, route, source = self.audit.check(row, row["reply"])
            self.assertEqual((method, route), ("GET", ROUTE))
            self.assertIn(source, ("operation", "default"))
        first = self.rows[0]
        with self.assertRaisesRegex(ValueError, r"object failed const"):
            self.audit.check(first, dict(first["reply"], object="list"))
        with self.assertRaisesRegex(ValueError, "Missing|No declared"):
            self.audit.check(dict(first, status=202), first["reply"])

    def test_operation_and_common_error_are_distinct(self):
        row = self.rows[-1]
        paths = self.schema["paths"]
        paths[ROUTE] = paths.pop("/v1" + ROUTE)
        operation = paths[ROUTE]["get"]
        error_schema = dict(type="object", required=["error"])
        self.schema["components"].setdefault("responses", {})["KnownError"] = {
            "content": {"application/json": {"schema": error_schema}}}
        operation["responses"] = {"4XX": {"$ref": "#/components/responses/KnownError"}}
        self.schema["components"]["schemas"]["ErrorResponse"] = error_schema
        audit = JsonResponseContract(self.schema, self.catalog)
        self.assertEqual(audit.check(row, row["reply"])[2], "operation")
        operation["responses"] = {}
        audit = JsonResponseContract(self.schema, self.catalog)
        self.assertEqual(audit.check(row, row["reply"])[2], "common_error")
        with self.assertRaisesRegex(ValueError, "failed required"):
            audit.check(row, {})

    def test_referenced_error_responses_must_resolve_locally(self):
        row = self.rows[-1]
        endpoint = self.schema["paths"]["/v1" + ROUTE]["get"]
        components = self.schema["components"].setdefault("responses", {})
        components["Cycle"] = {"$ref": "#/components/responses/Cycle"}
        for ref, message in (("#/components/responses/Cycle", "Circular response"),
                             ("https://example.invalid/unavailable", "local response")):
            endpoint["responses"] = {"404": {"$ref": ref}}
            with self.assertRaisesRegex(ValueError, message):
                JsonResponseContract(self.schema, self.catalog).check(row, row["reply"])

    def test_ambiguous_selectors_need_wire_query(self):
        row = dict(self.rows[0])
        routes = [["GET", ROUTE], ["GET", ROUTE + "?beta=1"]]
        audit = JsonResponseContract(self.schema, Catalog(routes))
        del row["query"]
        with self.assertRaisesRegex(ValueError, "Missing selector"):
            audit.check(row, row["reply"])
        row["query"] = [["beta", "1"]]
        self.assertEqual(audit.check(row, row["reply"])[1], ROUTE + "?beta=1")
        row["query"] *= 2
        with self.assertRaisesRegex(ValueError, "uncatalogued"):
            audit.check(row, row["reply"])

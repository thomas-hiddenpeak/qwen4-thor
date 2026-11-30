import json
from pathlib import Path
import unittest

from .json_response_contract import JsonResponseContract
from .sdk_business_evidence import Catalog


ROOT = Path(__file__).resolve().parents[2]
ROUTE = "/agents/environments/{environment_id}/files"
CAPTURE = ROOT/"docs/evidence/serve-environment-file-pages-20261129/cpu-requests.json"


class NegotiatedRetention(unittest.TestCase):
    def test_only_versioned_response_resources_change_enum(self):
        route = '/responses/{response_id}'
        params = {'anyOf': [{'type': 'string', 'enum': ['in_memory', '24h']}, {'type': 'null'}]}
        resource = {'type': 'object', 'properties': {'prompt_cache_retention': params, 'id': {'type': 'string'}},
                    'required': ['id']}
        reply = {'200': {'content': {'application/json': {'schema': {
            '$ref': '#/components/schemas/ModelResponseProperties'}}}}}
        compact = '/responses/compact'
        document = {'paths': {route: {'get': {'responses': reply}}, '/responses': {'post': {'responses': reply}},
                              compact: {'post': {'responses': reply}}},
                    'components': {'schemas': {'ModelResponseProperties': resource}}}
        audit = JsonResponseContract(document, Catalog([('GET', route), ('POST', '/responses'), ('POST', compact)]))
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
            create = dict(wire, method='POST', path='/v1/responses')
            self.assertEqual(audit.check_sdk(create, body, client=client), ('POST', '/responses', 'sdk_retention'))
            with self.assertRaisesRegex(ValueError, 'retention failed'):
                audit.check_sdk(dict(create, path='/v1'+compact), body, client=client)
        for client in ('python-2.33.0', 'python-3.42.1', 'python-3.55.1', 'node-7.47.0'):
            with self.assertRaisesRegex(ValueError, 'retention failed'):
                audit.check_sdk(wire, body, client=client)
            audit.check_sdk(wire, dict(body, prompt_cache_retention='in_memory'), client=client)
        with self.assertRaisesRegex(ValueError, 'retention failed'):
            audit.check(wire, body)
        self.assertEqual(params['anyOf'][0]['enum'], ['in_memory', '24h'])
        self.assertEqual(body['prompt_cache_retention'], 'in-memory')

    def test_beta_cancel_uses_its_own_properties_with_ordered_query_pairs(self):
        stable = '/responses/{response_id}/cancel'
        beta = stable + '?beta=true'
        def operation(name):
            schema = {'$ref': '#/components/schemas/' + name}
            return {'post': {'responses': {'200': {'content': {'application/json': {'schema': schema}}}}}}
        ttl = {'anyOf': [{'type': 'string', 'enum': ['in_memory', '24h']}, {'type': 'null'}]}
        resources = {name: {'type': 'object', 'required': ['view'], 'properties': {
            'view': {'const': view}, 'prompt_cache_retention': ttl}} for name, view in (
                ('ModelResponseProperties', 'standard'), ('BetaModelResponseProperties', 'beta'))}
        doc = {'paths': {stable: operation('ModelResponseProperties'), beta: operation('BetaModelResponseProperties')},
               'components': {'schemas': resources}}
        audit = JsonResponseContract(doc, Catalog([('POST', stable), ('POST', beta)]))
        wire = dict(method='POST', path='/v1/responses/resp_owned/cancel', status=200)
        for query, view, expected in (([], 'standard', stable), ([['beta', 'true']], 'beta', beta)):
            request = dict(wire, query=query)
            body = dict(view=view, prompt_cache_retention='in-memory')
            self.assertEqual(audit.check_sdk(request, body, client='python-2.8.1'), ('POST', expected, 'sdk_retention'))
            with self.assertRaisesRegex(ValueError, 'view failed const'):
                audit.check_sdk(request, dict(body, view='wrong'), client='python-2.8.1')
            with self.assertRaisesRegex(ValueError, 'retention failed'):
                audit.check_sdk(request, body, client='python-3.55.1')
        self.assertEqual(ttl['anyOf'][0]['enum'], ['in_memory', '24h'])


class VectorBatchPresentation(unittest.TestCase):
    def test_negotiation_preserves_the_upstream_and_checks_other_fields(self):
        route = '/vector_stores/{vector_store_id}/file_batches/{batch_id}'
        sdk_type = 'vector_store.files_batch'
        public_type = 'vector_store.file_batch'
        name = 'VectorStoreFileBatchObject'
        schema = {'type': 'object', 'required': ['id', 'object'], 'properties': {
            'object': {'type': 'string', 'enum': [public_type]}, 'id': {'type': 'string'}}}
        ref = {'$ref': '#/components/schemas/'+name}
        doc = {'components': {'schemas': {name: schema}}, 'paths': {route: {'get': {'responses': {
            '200': {'content': {'application/json': {'schema': ref}}}}}}}}
        audit = JsonResponseContract(doc, Catalog([('GET', route)]))
        wire = dict(method='GET', path='/v1/vector_stores/vs_one/file_batches/vsfb_one', status=200)
        public = dict(id='vsfb_one', object=public_type)
        legacy = dict(public, object=sdk_type)
        self.assertEqual(audit.check(wire, public), ('GET', route, 'operation'))
        with self.assertRaisesRegex(ValueError, 'enum'):
            audit.check(wire, legacy)
        for client, lang, version in [('python-3.55.1', 'python', '3.55.1'), ('node-7.47.0', 'js', '7.47.0')]:
            hint = dict(wire, sdk_language=lang, sdk_version=version)
            with self.subTest(client=client):
                self.assertEqual(audit.check_sdk(hint, legacy, client=client), ('GET', route, 'sdk_vector_batch'))
                with self.assertRaisesRegex(ValueError, 'enum'):
                    audit.check_sdk(hint, public, client=client)
                with self.assertRaisesRegex(ValueError, 'type'):
                    audit.check_sdk(hint, dict(legacy, id=7), client=client)
                with self.assertRaisesRegex(ValueError, 'identity'):
                    audit.check_sdk(dict(hint, sdk_version='99.0.0'), legacy, client=client)
        self.assertEqual(audit.check_sdk(wire, public, client='python-99.0.0'), ('GET', route, 'operation'))
        self.assertEqual(schema['properties']['object']['enum'], [public_type])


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


class ResponsesSelectors(unittest.TestCase):
    base = '/responses/compact'
    beta = base + '?beta=true'
    catalog = Catalog([('POST', base), ('POST', beta)])

    @staticmethod
    def operation(schema):
        return {'post': {'responses': {'200': {'content': {'application/json': {'schema': schema}}}}}}

    def test_standard_and_beta_use_their_declared_schema(self):
        standard = self.operation({'type': 'string'})
        beta = self.operation({'type': 'integer'})
        wire = dict(method='POST', path='/v1/responses/compact', status=200)
        for prefix in ('', '/v1'):
            with self.subTest(prefix=prefix):
                audit = JsonResponseContract({'paths': {
                    self.base: standard, prefix + self.beta: beta}}, self.catalog)
                for selector, good, bad, route in (
                        ('beta=true', 17, '17', self.beta), ('', '17', 17, self.base)):
                    request = dict(wire, query=selector)
                    self.assertEqual(audit.check(request, good), ('POST', route, 'operation'))
                    with self.assertRaisesRegex(ValueError, 'failed type'):
                        audit.check(request, bad)

    def test_exact_path_without_the_method_cannot_use_the_standard_method(self):
        paths = {self.base: self.operation({}), self.beta: {'get': {}}}
        audit = JsonResponseContract({'paths': paths}, self.catalog)
        wire = dict(method='POST', path='/v1/responses/compact', status=400, query='beta=true')
        with self.assertRaisesRegex(ValueError, 'Missing operation'):
            audit.check(wire, {})

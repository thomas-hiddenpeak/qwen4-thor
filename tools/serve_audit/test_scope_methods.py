import json
from pathlib import Path
import unittest

from .scope_methods import compare
from .scope_routes import METHODS


DOCS = Path(__file__).resolve().parents[2] / "docs"


class ScopedMethodsTest(unittest.TestCase):
    def test_application_matrix_counts_the_current_chat_and_http_contract(self):
        schema = json.loads((DOCS / "serve-chat-request-v1.schema.json").read_bytes())
        spec = json.loads((DOCS / "serve-openapi-bundle-v1.json").read_bytes())
        paths = spec["paths"]
        fields = len(schema["properties"])
        methods = sum(len(METHODS.intersection(item)) for item in paths.values())
        expected = f"| {fields} | {len(paths)} | {methods} |"

        guide = (DOCS / "APPLICATION_SERVICE.md").read_text(encoding="utf-8")
        marker = "<!-- q4t-current-contract-counts -->"
        self.assertEqual(guide.count(marker), 1, "Missing or duplicate API count table")
        table = guide.split(marker, 1)[1].lstrip("\n").split("\n\n", 1)[0]
        self.assertEqual(table.splitlines()[-1], expected,
                         "Update the API count table for the checked-in schemas")

    def test_model_read_and_organization_owner_delete_share_one_path(self):
        path = '/models/{model}'
        scope = dict(endpoints=[dict(path=path, tasks=['A06'],
                                     scope='required_inference_or_application_service')])
        deletion = dict(operationId='deleteModel', summary='Delete a fine-tuned model',
                        description='You must have the Owner role in your organization.',
                        responses={'200': {}})
        official = dict(paths={path: dict(get=dict(responses={'200': {}}), delete=deletion)})
        issued = dict(paths={'/v1/models/{id}': dict(delete=dict(responses={'403': {}}))})
        result = compare(scope, official, issued)
        self.assertEqual(result['methods_on_required_paths'], 2)
        self.assertEqual(result['required_methods'], 1)
        self.assertEqual(result['missing_declaration'], 1)
        self.assertEqual([r['method'] for r in result['rows']], ['GET'])
        self.assertEqual(result['excluded_methods_on_required_paths'][0]['issued_success'], [])
        deletion['summary'] = 'Unload a served model'
        with self.assertRaisesRegex(ValueError, 'Review changed platform scope'):
            compare(scope, official, issued)

    def test_selector_missing_status_and_excluded_platform(self):
        paths = ['/jobs', '/jobs?beta=true', '/platform']
        scope = dict(endpoints=[dict(path=p, tasks=['A08'],
            scope=('excluded_platform_management_by_user' if p == '/platform'
                   else 'required_inference_or_application_service')) for p in paths])
        def operation(code):
            return dict(responses={code: {}, 'default': {}})
        official = dict(paths={'/jobs': dict(get=operation('200'), post=operation('201')),
                               '/jobs?beta=true': dict(post=operation('201')),
                               '/platform': dict(delete=operation('200'))})
        issued = dict(paths={'/v1/jobs': dict(get=operation('200'), post=operation('200'))})
        result = compare(scope, official, issued)
        self.assertEqual((result['required_methods'], result['missing_declaration'],
                          result['exact_success_declarations'],
                          result['declared_with_different_success']), (3, 1, 1, 1))
        del official['paths']['/jobs?beta=true']
        with self.assertRaisesRegex(ValueError, 'catalogue'):
            compare(scope, official, issued)

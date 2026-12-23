"""Contract for the explicit migration helper. No requests or tool execution."""
from copy import deepcopy
from decimal import Decimal
import json
from pathlib import Path
import unittest

if __package__:
    from .chat_client import ProtocolError
    from .legacy_tools import migrate_legacy_functions as migrate
else:
    from chat_client import ProtocolError
    from legacy_tools import migrate_legacy_functions as migrate


VECTORS = json.loads((Path(__file__).resolve().parents[2] /
                      "tests/fixtures/legacy_functions.json").read_bytes())


class Migration(unittest.TestCase):
    def test_named_and_history_are_independent(self):
        source = deepcopy(VECTORS["named"])
        actual = migrate(source)
        self.assertEqual(source, VECTORS["named"])
        for key in ("model", "messages", "metadata", "stream", "stream_options"):
            self.assertEqual(actual[key], source[key])
        self.assertNotIn("functions", actual)
        self.assertNotIn("function_call", actual)
        self.assertIs(actual["parallel_tool_calls"], False)
        self.assertEqual(actual["tool_choice"], dict(type="function", function={"name": "c"}))
        self.assertEqual(actual["tools"], [dict(type="function", function=f) for f in source["functions"]])
        actual["tool_choice"]["function"]["name"] = "b"
        actual["tools"][2]["function"]["parameters"]["required"].clear()
        actual["messages"][1]["function_call"]["arguments"] = "{}"
        self.assertEqual(source, VECTORS["named"])

    def test_selection_and_parallelism(self):
        for parallel in (False, True):
            for choice in (None, "none", "auto"):
                reply = migrate(dict(VECTORS["named"], parallel_tool_calls=parallel, function_call=choice))
                self.assertIs(reply["parallel_tool_calls"], parallel)
                self.assertEqual("tool_choice" in reply, choice is not None)
                self.assertEqual(reply.get("tool_choice"), choice)
        bare = migrate(dict(messages=VECTORS["named"]["messages"], function_call="none"))
        self.assertNotIn("tools", bare)
        self.assertEqual(bare["tool_choice"], "none")

    def test_exact_limits_and_schema_constants(self):
        values = [2**63 + 1, Decimal("0.10000000000000000001")]
        functions = [dict(name=f"f_{i}") for i in range(128)]
        functions[-1]["parameters"] = {"enum": values}
        request = dict(messages=VECTORS["named"]["messages"], functions=functions)
        self.assertEqual(migrate(request)["tools"][-1]["function"]["parameters"]["enum"], values)
        functions.append(dict(name="excess"))
        with self.assertRaisesRegex(ProtocolError, "^functions$"):
            migrate(request)

    def test_reject_ambiguous_or_invalid_controls(self):
        for path, fields in VECTORS["invalid"]:
            request = dict({"messages": [{"role": "user", "content": "q"}]}, **fields)
            original = deepcopy(request)
            with self.subTest(path=path), self.assertRaises(ProtocolError) as error:
                migrate(request)
            self.assertEqual(str(error.exception), path)
            self.assertEqual(request, original)

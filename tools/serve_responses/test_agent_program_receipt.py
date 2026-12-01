import json
import unittest

from tools.serve_responses.agent_program_receipt import check_program


class ProgramReceiptTest(unittest.TestCase):
    def setUp(self):
        self.selection = {"path": "docs/MODEL.md", "start_line": 1, "line_count": 3}
        self.citation = "[docs/MODEL.md:L1-L3]"
        self.call = "call_p_2b772a8434c1ea869c80bbd9a1babd8d66ff45e24180e8d7ce81ad8d"
        self.mcp = "mcp_p_a9ef32fe0d99676c00274894895de2c0fab8810e57cc64a2bf6c0d58"
        caller = {"type": "program", "caller_id": "pc_fixture"}
        self.result = dict(type="function_call_output", caller=caller, call_id=self.call,
                           output=json.dumps(self.selection))
        self.remote = dict(type="mcp_call", id=self.mcp, status="completed", server_label="project",
                           name="read_project_record", arguments=json.dumps(self.selection),
                           output=json.dumps({"structuredContent": {"source": {"citation": self.citation}}}))
        self.terminal = dict(type="program_output", id="prog_out_fixture", call_id="pc_fixture",
                             status="completed", result=self.citation)
        self.data = dict(history=[dict(type="program", call_id="pc_fixture"),
                                  dict(type="function_call", call_id=self.call, caller=caller,
                                       name="select_project_record", arguments="{}"), self.result],
                         response=dict(id="resp_fixture", output=[self.remote, self.terminal]))

    def verify(self):
        return check_program(self.data, self.call, self.selection, self.citation)

    def test_nested_read(self):
        self.assertEqual(self.verify()["mcp"], self.mcp)

    def test_direct_read_returning_the_same_citation(self):
        self.remote["id"] = "mcp_direct"
        with self.assertRaisesRegex(RuntimeError, "MCP call"):
            self.verify()

    def test_different_previous_result_order(self):
        self.result["output"] = json.dumps(dict(reversed(self.selection.items())))
        with self.assertRaisesRegex(RuntimeError, "MCP call"):
            self.verify()

    def test_terminal_from_another_program(self):
        self.terminal["call_id"] = "pc_other"
        with self.assertRaisesRegex(RuntimeError, "program ended"):
            self.verify()

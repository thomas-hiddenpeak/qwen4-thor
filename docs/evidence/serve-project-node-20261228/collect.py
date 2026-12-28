"""Replay the public device receipt with two installed SDKs and no network."""
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest

HERE = Path(__file__).resolve().parent
SOURCE = 'docs/evidence/native-device-20261228/issued.json'
TOOLS = '06b20eca9ed826381940ba6a60586ec62da07a20'


def main(checkout, sdk6, sdk7):
    checkout = Path(checkout).resolve(strict=True)
    head = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=checkout, text=True)
    if head.strip() != TOOLS or subprocess.check_output(['git', 'status', '--porcelain'], cwd=checkout):
        raise RuntimeError('use the clean, pinned tools checkout')
    sys.path.insert(0, str(checkout / 'tests'))
    import test_node_project as test

    if test.ROOT != checkout:
        raise RuntimeError('wrong client')
    data = (HERE.parents[2] / SOURCE).read_bytes()
    rows = []

    class RecordRead(test.NodeProject):
        def runTest(self):
            target = self.root / SOURCE
            target.parent.mkdir(parents=True)
            target.write_bytes(data)
            self.mode(mode, paths=[SOURCE])
            config = json.loads(self.config.read_bytes())
            self.config.write_text(json.dumps(dict(config, start=4, count=4)))
            if mode == 'followup-cut':
                with self.assertRaises(test.JsSdkError):
                    self.query(stream)
                answer = None
            else:
                answer = self.query(stream)
            before = self.calls.read_bytes()
            requests = self.requests()
            self.assertEqual(len(requests), 3)
            self.assertEqual(self.launch.call_count, 3)
            tools = [m for m in requests[-1]['request']['messages'] if m['role'] == 'tool']
            self.assertEqual(len(tools), 1)
            result = json.loads(tools[0]['content'])
            self.assertIs(result['ok'], True)
            states = [test.inspect_recovery(self.journal) for _ in range(2)]
            self.assertEqual(states[0], states[1])
            self.assertEqual(self.calls.read_bytes(), before)
            state = states[0]
            rows.append(dict(sdk=self.version, stream=stream, mode=mode,
                             requests=[r['url'] for r in requests], source=result['source'],
                             answer=answer, state=state['state'], retry=state['automatic_retry'],
                             starts=state['attempted_tool_calls'], results=state['completed_tool_calls'],
                             bytes_captured=[(self.journal / f'round-{i:02d}-wire.bin').stat().st_size
                                             for i in range(2)]))

    for version, sdk in [('6.34.0', sdk6), ('7.47.0', sdk7)]:
        os.environ.update(Q4T_PROJECT_TEST_SDK=sdk, Q4T_PROJECT_TEST_VERSION=version)
        for stream, mode in [(False, 'normal'), (True, 'normal'), (True, 'followup-cut')]:
            if not unittest.TextTestRunner().run(RecordRead()).wasSuccessful():
                raise SystemExit(1)
    print(json.dumps(dict(tools=TOOLS, cases=rows), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main(*sys.argv[1:])

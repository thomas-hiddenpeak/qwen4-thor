"""Exercise registry discovery, exact native verdicts and the shared deadline."""
from contextlib import redirect_stdout
from io import BytesIO, TextIOWrapper
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

from tools.ci import host_registry as runner


# Both processes must announce their own fixture directory before either can
# succeed. No network connection or timing comparison is needed.
FIXTURE = r"""#!/usr/bin/env python3
import os
from pathlib import Path
import sys
import time

if sys.argv[1:] == ['--list']:
    print('batch_one\nresponse_case\nbatch_two\nnext')
    sys.exit(0)
assert len(sys.argv) == 3 and sys.argv[1] == '--required-list'
folder = Path(os.environ['Q4T_TEST_OUTPUT_DIR'])
assert folder == Path(os.environ['TMPDIR']) == Path(sys.argv[2]).parent
cases = Path(sys.argv[2]).read_text().splitlines()
assert cases in (['batch_one', 'batch_two'], ['response_case', 'next'])
batch = cases[0] == 'batch_one'
(folder.parent / ('a' if batch else 'b')).write_text(str(folder))
peer = folder.parent / ('b' if batch else 'a')
until = time.monotonic() + 5
while not peer.exists():
    assert time.monotonic() < until
    time.sleep(.01)
print('fixture output')
for case in cases:
    print('[PASS]', case)
print('2 tests, 2 passed, 0 failed, 0 skipped')
if batch and os.environ.get('ABORT_AFTER_VERDICTS') == '1':
    sys.exit(3)
"""


class HostRegistry(unittest.TestCase):
    def test_full_registry_once_in_original_order_per_group(self):
        groups = runner.partition(b'batch_one\r\nother\nbatch_two\nthird\n')
        self.assertEqual(groups, dict(batch=[b'batch_one', b'batch_two'],
                                      other=[b'other', b'third']))
        self.assertEqual(runner.partition(b'plain\n'), dict(other=[b'plain']))

    def test_ambiguous_registry_stops_before_launch(self):
        for raw in (b'', b'\n', b'batch_a\nbatch_a\n', b'a\n\nb', b'a\nb \n',
                    b'#ignored', b'--allow-skips', b'\xff', b'bad\0name'):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                runner.partition(raw)

    def test_wrong_missing_duplicate_or_skipped_results_are_rejected(self):
        a, b = b'[PASS] a\n', b'[PASS] b\n'
        summary = b'2 tests, 2 passed, 0 failed, 0 skipped\n'
        for lines in ([a, summary], [a, b], [a, b, summary, summary],
                      [a, a, summary], [a, b, b, summary], [b, a, summary],
                      [a, summary, b], [a, b'[PASS] unknown\n', summary],
                      [a, b'[SKIP] b: missing\n', summary],
                      [a, b'[FAIL] b: mismatch\n', summary],
                      [a, b, b'2 tests, 1 passed, 1 failed, 0 skipped\n']):
            with self.subTest(lines=lines), redirect_stdout(TextIOWrapper(BytesIO())), \
                    self.assertRaises(ValueError):
                runner.check_output('other', [b'a', b'b'], lines)

    def exercise(self, *, abort):
        base = Path.cwd() / 'build'
        base.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=base) as temp:
            parent = Path(temp)
            work = parent / 'public-host-tests'
            work.mkdir()
            binary = parent / 'test registry'
            binary.write_text(FIXTURE)
            binary.chmod(0o700)
            env = dict(os.environ, Q4T_TEST_OUTPUT_DIR=str(work), TMPDIR=str(work),
                       ABORT_AFTER_VERDICTS='1' if abort else '0')
            result = subprocess.run([sys.executable, '-IB', runner.__file__, str(binary)],
                                    capture_output=True, env=env, timeout=20)
            self.assertNotEqual((parent/'a').read_text(), (parent/'b').read_text())
            return result

    def test_concurrent_processes_produce_one_exact_summary(self):
        result = self.exercise(abort=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.count(b'fixture output'), 2)
        self.assertEqual(result.stdout.count(b'[PASS] '), 4)
        self.assertEqual(re.findall(rb'^\d+ tests, .*$', result.stdout, re.M),
                         [b'4 tests, 4 passed, 0 failed, 0 skipped'])

    def test_process_failing_after_last_verdict_cannot_pass(self):
        result = self.exercise(abort=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn(b'4 tests,', result.stdout)


if __name__ == '__main__':
    unittest.main()

"""No network, model, or real signal is used by these fault-driver controls."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path.cwd())]
import step


class Guards(unittest.TestCase):
    def test_only_one_exact_decoder_child(self):
        begin = dict(kind='request', event='begin')
        records = [begin, dict(kind='request', stage='grammar_compile', event='stage'),
                   dict(kind='request', event='admitted'),
                   dict(kind='request', event='stage', stage='decode', elapsed_ms=45)]
        model = Mock(pid=81)
        model.poll.return_value = None
        future = Mock()
        future.done.return_value = False
        child = dict(ppid=81, start_ticks=17, argv=['q4t', '--q4t-grammar-worker'])
        snapshot = {81: dict(start_ticks=8, ppid=5, argv=[]), 82: child}
        for initial, second, events, matches in (
                ({**snapshot, 83: child}, snapshot, records, True),
                ({**snapshot, 82: dict(child, ppid=80)}, snapshot, records, True),
                (snapshot, {**snapshot, 82: dict(child, start_ticks=18)}, records, True),
                (snapshot, {**snapshot, 82: dict(child, argv=['q4t'])}, records, True),
                (snapshot, snapshot, [begin] + records, True),
                (snapshot, snapshot, records, False)):
            with patch.object(step.privacy, 'read_log', return_value=dict(events=events)), \
                 patch.object(step.gpu_exclusive, 'processes', side_effect=[initial, second]), \
                 patch.object(step.os, 'pidfd_open', return_value=-1), \
                 patch.object(step.os, 'close'), patch.object(step.os.path, 'samefile', return_value=matches), \
                 patch.object(step.signal, 'pidfd_send_signal') as send:
                with self.assertRaises((ValueError, AssertionError)):
                    step.stall(model, 8, None, None, future)
                send.assert_not_called()

    def test_failure_is_precise(self):
        body = dict(error=dict(code=step.TARGET))
        self.assertEqual(step.validate_failure(503, json.dumps(body)), body)
        for status, row in ((200, body), (502, body), (503, dict(error=dict(code='constraint_compile_timeout'))),
                            (503, dict(body, output=[])), (503, dict(body, usage={})),
                            (503, dict(body, choices=[]))):
            with self.assertRaises(AssertionError):
                step.validate_failure(status, json.dumps(row))


if __name__ == '__main__':
    unittest.main()

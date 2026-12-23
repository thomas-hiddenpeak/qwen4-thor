import unittest

from tools.serve_startup_memory import nvmap_accounting as nvmap


HEADER = b'CLIENT           PROCESS      PID        SIZE\n'


class NvMapAccountingTest(unittest.TestCase):
    def test_matches_the_whole_pid_and_allows_spaces_in_the_process_name(self):
        data = HEADER + b'user program with spaces 823 256K\nuser short 1823 1024K\ntotal 1280K\n'
        self.assertEqual(nvmap.client_counters(data, 823), ([256 * 1024], 1280 * 1024))

    def test_absent_pid_and_observed_zero_have_distinct_results(self):
        data = HEADER + b'user python3 823 0K\ntotal 0K\n'
        self.assertEqual(nvmap.client_counters(data, 823), ([0], 0))
        self.assertEqual(nvmap.client_counters(data, 23), ([], 0))
        self.assertEqual(nvmap.client_counters(HEADER + b'total 0K\n', 23), ([], 0))

    def test_multiple_client_rows_are_preserved(self):
        data = HEADER + b'user worker 31 128K\nuser worker 31 12K\ntotal 140K\n'
        self.assertEqual(nvmap.client_counters(data, 31), ([12288, 131072], 140 * 1024))

    def test_truncated_malformed_or_excessive_input_is_unavailable(self):
        for data in (b'', HEADER, HEADER + b'total 1K', HEADER + b'user p x 1K\ntotal 1K\n',
                     HEADER + b'user p 4 1M\ntotal 1K\n', HEADER + b'total -1K\n',
                     b'CLIENT SIZE\ntotal 1K\n', b'x' * nvmap.TABLE_LIMIT + b'\n'):
            with self.subTest(size=len(data)), self.assertRaises(ValueError):
                nvmap.client_counters(data, 4)

    def test_optional_meminfo_counter_preserves_missing_and_zero(self):
        self.assertIsNone(nvmap.meminfo_nvmap(b'MemAvailable: 10000 kB'))
        self.assertEqual(nvmap.meminfo_nvmap(b'NvMapMemUsed: 0 kB'), 0)
        self.assertEqual(nvmap.meminfo_nvmap(b'NvMapMemUsed: 10 kB'), 10240)
        with self.assertRaises(ValueError):
            nvmap.meminfo_nvmap(b'NvMapMemUsed: 10 MB')

    def test_unattributed_or_changing_rows_have_no_scalar_delta(self):
        for ambiguous in ([], [[]], [[0], []], [[0, 0]], [[10], [20]]):
            with self.subTest(ambiguous=ambiguous):
                self.assertIsNone(nvmap.single_client_delta(ambiguous, [[0]]))
                self.assertIsNone(nvmap.single_client_delta([[0]], ambiguous))
        self.assertEqual(nvmap.single_client_delta([[4096], [4096]], [[2048], [2048]]), -2048)
        self.assertEqual(nvmap.single_client_delta([[0]], [[0]]), 0)


if __name__ == '__main__':
    unittest.main()

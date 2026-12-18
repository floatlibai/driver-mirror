"""CPU-only. Run with PYTHONPATH=. python3 probes/test_gate.py"""
from unittest.mock import patch
import unittest
from gate import wait_idle


class TestObserver(unittest.TestCase):
    @patch('gate.time.sleep')
    def test_busy_resets_consecutive_samples(self, sleep):
        def sample(die, pid=0):
            return dict(hbm=[100, 100, 95, die], procs=[[], [], [], [pid] if pid else []])

        rows = [sample(110), sample(110, 1), sample(109), sample(111), sample(110), sample(109)]
        wait_idle(lambda _: rows.pop(0), [100]*4, 'recall1')
        self.assertEqual(rows, [])
        self.assertEqual(sleep.call_count, 5)

    def test_no_confirmation_on_timeout_or_short_read(self):
        busy = dict(hbm=[1, 12], procs=[[], []])
        with self.assertRaises(TimeoutError):
            wait_idle(lambda _: busy, [1, 1], 'recall2', timeout=0)
        with self.assertRaises(RuntimeError):
            wait_idle(lambda _: busy, [1]*4, 'recall3')


if __name__ == '__main__':
    unittest.main()

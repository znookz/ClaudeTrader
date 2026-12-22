import unittest

from .oracle import compare
from .test_runner import synth


class TestOracle(unittest.TestCase):
    """สัญญาณของบอทต้องตรงกับตัวตรวจอิสระทุกตัว (ข้อมูลจริง: python -m tests.handbook.oracle)"""

    def test_same_signals(self):
        total, setups = 0, set()
        for seed in (24, 15, 4):
            want, got = compare(synth(60, seed), tick=0.01)
            self.assertEqual(got, want)
            total += len(got)
            setups |= {x[1] for x in got}
        self.assertGreater(total, 20)
        self.assertGreaterEqual(len(setups), 4)


if __name__ == "__main__":
    unittest.main()

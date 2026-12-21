import unittest
from pathlib import Path

from outlook import build, forecast, gap, monthly


class OutlookTests(unittest.TestCase):
    def test_forecast(self):
        series = dict(enumerate(range(61)))
        self.assertEqual(forecast(series, 60, 3), (63, 0, 0))
        series[60] += 1
        point, ci, pi = forecast(series, 60, 3)
        self.assertAlmostEqual(point, 64.05)
        self.assertAlmostEqual(ci, 2.001 * 3 / 60)
        self.assertGreater(pi, ci)
        del series[20]
        self.assertIsNone(forecast(series, 60, 3))

    def test_gaps(self):
        x = dict(enumerate([5]*12 + [5.5]*3))
        self.assertEqual(gap(x, 14), .5)
        del x[4]
        self.assertIsNone(gap(x, 14))
        row = {"s": "2020-12", "v": [1, None, 2], "f": "M"}
        self.assertEqual(monthly({"series": {"x||Canada": row}}, "x"),
                         {24251: 1, 24253: 2})

    def test_static_report(self):
        root = Path(__file__).parent / "docs"
        self.assertEqual(build(root), (root / "outlook.html").read_text(encoding="utf-8"))

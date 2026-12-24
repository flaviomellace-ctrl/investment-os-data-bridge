"""24/12/2026: short interest da FINRA. Regola SHORT_SU invariata (+30% su due rilevazioni prima); MISSING mai zero."""
import datetime as dt
import sys
import unittest
from pathlib import Path
from unittest import mock

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import early_warning as ew  # noqa: E402


def row(sym, date, qty, dtc=3.1, split=None):
    return {"symbolCode": sym, "settlementDate": date, "currentShortPositionQuantity": qty, "daysToCoverQuantity": dtc,
            "stockSplitFlag": split}


class Finra(unittest.TestCase):
    def setUp(self):
        for p in (mock.patch.object(ew, "TODAY", dt.date(2026, 12, 24)), mock.patch.object(ew.time, "sleep", lambda s: None)):
            p.start()
            self.addCleanup(p.stop)

    def test_one_request_sorted_by_date(self):
        r = mock.Mock(status_code=200)
        r.json.return_value = [row("A", "2026-10-30", 100), row("A", "2026-11-30", 131), row("A", "2026-11-13", 90),
                               row("B", "2026-11-30", 50), row("C", "2026-11-30", None)]
        with mock.patch.object(ew.requests, "post", return_value=r) as post:
            s = ew.finra_short(["A", "B", "C"])
        self.assertEqual(post.call_count, 1)
        d, q, dtc, ch, st = ew.short_interest(s["A"])
        self.assertEqual((d, q, dtc, round(ch, 6), st), ("2026-11-30", 131.0, 3.1, 31.0, "PRESENT"))
        self.assertIsNone(ew.short_interest(s["B"])[3])      # una sola rilevazione: variazione non calcolabile
        self.assertNotIn("C", s)
        self.assertIsNone(ew.short_interest(s.get("C")))

    def test_source_down_is_missing(self):
        with mock.patch.object(ew.requests, "post", side_effect=requests.exceptions.ReadTimeout()) as post:
            self.assertEqual(ew.finra_short(["A"]), {})
        self.assertEqual(post.call_count, 2)

    def test_split_and_old_data_do_not_ring(self):
        rows = [row("A", "2026-11-30", 400, split="S"), row("A", "2026-11-13", 100), row("A", "2026-10-30", 100)]
        self.assertIsNone(ew.short_interest(rows)[3])
        old = [row("A", "2026-10-15", 200), row("A", "2026-09-30", 100), row("A", "2026-09-15", 100)]
        self.assertEqual(ew.short_interest(old)[4], "STALE")


if __name__ == "__main__":
    unittest.main()

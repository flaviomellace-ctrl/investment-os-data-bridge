"""24/12/2026: fonte ferma = codice 75 (avviso); ogni altro esito senza dati = 1 (guasto). I file non vengono toccati."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import estimates_snapshot as es  # noqa: E402


class SourceDown(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        (self.dir / "u.csv").write_text("ticker\n" + "\n".join(f"T{i}" for i in range(40)) + "\n")
        (self.dir / "x.txt").write_text("SYF\n")
        env = {k: v for k, v in os.environ.items() if k != "EST_LIMIT"}
        for p in (mock.patch.object(es, "UNIVERSE", self.dir / "u.csv"), mock.patch.object(es, "EXTRA", self.dir / "x.txt"),
                  mock.patch.object(es, "ARCH", self.dir / "arch"), mock.patch.object(es, "CUR", self.dir),
                  mock.patch.object(es.time, "sleep", lambda s: None), mock.patch.dict(es._NET, {"fails": 0}),
                  mock.patch.dict(os.environ, env, clear=True)):
            p.start()
            self.addCleanup(p.stop)

    def run_with(self, getter):
        with mock.patch.object(es.S, "get", getter):
            rc = es.main()
        self.assertFalse((self.dir / "arch").exists())
        return rc

    def test_timeout_is_source_down(self):
        self.assertEqual(self.run_with(mock.Mock(side_effect=requests.exceptions.ReadTimeout())), 75)

    def test_other_failures_stay_red(self):
        for code, body in ((403, {}), (200, {"data": None})):
            with self.subTest(code=code):
                r = mock.Mock(status_code=code)
                r.json.return_value = body
                self.assertEqual(self.run_with(mock.Mock(return_value=r)), 1)


if __name__ == "__main__":
    unittest.main()

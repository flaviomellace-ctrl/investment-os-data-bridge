"""24/12/2026: con Nasdaq fermo i fondamentali SEC si salvano e i dati di mercato diventano MISSING, mai vecchi o zero."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import enrich_br05_market as br  # noqa: E402

MARKET = ["market_price", "market_cap", "market_data_as_of", "market_data_retrieved_at_utc", "market_data_source",
          "market_data_source_symbol", "market_data_as_of_status", "market_data_status"]
GOOD = "2026-12-14T22:43:00+00:00"


def resp(code, payload):
    r = mock.Mock(status_code=code)
    r.json.return_value = payload
    return r


class Br05SourceDown(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cur = self.root / "data" / "current"
        self.cur.mkdir(parents=True)
        for n in ("sp500_fundamentals.csv", "sp500_coverage.csv", "status.md", "manifest.json"):
            shutil.copy(ROOT / "data" / "current" / n, self.cur / n)
        f = self.read()
        f["market_price"], f["market_cap"], f["market_data_status"] = "123.4", "5000000000", "PRESENT"
        f["market_data_retrieved_at_utc"] = GOOD
        f.to_csv(self.cur / "sp500_fundamentals.csv", index=False)
        self.bridge_rewrites_manifest()
        for name, file in (("DATA_DIR", ""), ("FUNDAMENTALS_PATH", "sp500_fundamentals.csv"),
                           ("COVERAGE_PATH", "sp500_coverage.csv"), ("STATUS_PATH", "status.md"),
                           ("MANIFEST_PATH", "manifest.json")):
            self.patch(mock.patch.object(br, name, self.cur / file))
        self.patch(mock.patch.dict(os.environ, {"FMP_API_KEY": "prova"}))

    def patch(self, p):
        p.start()
        self.addCleanup(p.stop)

    def bridge_rewrites_manifest(self):
        """Come nel job reale: bridge.py riscrive il manifest senza il blocco BR-05."""
        m = json.loads((self.cur / "manifest.json").read_text())
        m.pop("br05_market_enrichment", None)
        (self.cur / "manifest.json").write_text(json.dumps(m))

    def read(self):
        return pd.read_csv(self.cur / "sp500_fundamentals.csv", dtype=str, keep_default_na=False)

    def block(self):
        return json.loads((self.cur / "manifest.json").read_text())["br05_market_enrichment"]

    def run_with(self, get):
        with mock.patch.object(requests.Session, "get", get):
            return br.main()

    def test_source_down_keeps_sec_and_blanks_market(self):
        cases = {"timeout": mock.Mock(side_effect=requests.exceptions.ReadTimeout()),
                 "http 503": mock.Mock(return_value=resp(503, {})),
                 "vuota": mock.Mock(return_value=resp(200, {"data": None}))}
        start = (self.cur / "sp500_fundamentals.csv").read_bytes()
        for name, get in cases.items():
            with self.subTest(name):
                (self.cur / "sp500_fundamentals.csv").write_bytes(start)
                self.bridge_rewrites_manifest()
                before = self.read()
                self.assertEqual(self.run_with(get), 75)
                self.assertEqual(get.call_count, 1)      # nessun uso di FMP sull'intero listino
                after = self.read()
                self.assertEqual(set(after["market_data_status"]), {"MISSING"})
                self.assertTrue((after[[c for c in MARKET if c != "market_data_status"]] == "").all().all())
                self.assertEqual(list(after["ticker"]), list(before["ticker"]))
                for c in [c for c in before.columns if c not in MARKET]:
                    x, y = pd.to_numeric(before[c], errors="coerce"), pd.to_numeric(after[c], errors="coerce")
                    self.assertTrue(((before[c] == after[c]) | ((x - y).abs() <= x.abs() * 1e-12)).all(), c)
                b = self.block()
                self.assertEqual((b["market_data_status"], b["coverage_price_and_market_cap_pct"], b["last_present_at_utc"]),
                                 ("MISSING", 0.0, GOOD))

    def test_second_week_down_then_back(self):
        down = mock.Mock(side_effect=requests.exceptions.ReadTimeout())
        self.assertEqual(self.run_with(down), 75)
        self.bridge_rewrites_manifest()
        self.assertEqual(self.run_with(down), 75)
        self.assertEqual((self.block()["market_data_status"], self.block()["last_present_at_utc"]), ("MISSING", None))
        rows = [{"symbol": t.replace(".", "/"), "lastsale": "$10.5", "marketCap": "2000000000"}
                for t in self.read()["ticker"]]
        self.assertEqual(self.run_with(mock.Mock(return_value=resp(200, {"data": {"rows": rows}}))), 0)
        self.assertEqual(set(self.read()["market_data_status"]), {"PRESENT"})
        self.assertEqual(self.block()["market_data_status"], "PRESENT")

    def test_partial_coverage_still_writes_nothing(self):
        raw = (self.cur / "sp500_fundamentals.csv").read_bytes()
        rows = [{"symbol": "AAPL", "lastsale": "$10.5", "marketCap": "2000000000"}]
        with mock.patch.object(br, "fetch_fmp_quote", lambda **k: (None, 429)), self.assertRaises(SystemExit):
            self.run_with(mock.Mock(return_value=resp(200, {"data": {"rows": rows}})))
        self.assertEqual((self.cur / "sp500_fundamentals.csv").read_bytes(), raw)

    def test_health_check_reports_missing_even_if_recent(self):
        self.assertEqual(self.run_with(mock.Mock(side_effect=requests.exceptions.ReadTimeout())), 75)
        shutil.copytree(ROOT / "src", self.root / "src", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy(ROOT / "data" / "current" / "watchlist_prices.csv", self.cur)   # letto senza protezione
        out = subprocess.run([sys.executable, str(self.root / "src" / "health_check.py")], capture_output=True, text=True)
        self.assertEqual(out.returncode, 1, out.stderr)
        problems = out.stdout.split("## In regola")[0]
        self.assertIn("Prezzo e capitalizzazione S&P 500 (settimanale): MISSING", problems)
        self.assertIn(GOOD, problems)


if __name__ == "__main__":
    unittest.main()

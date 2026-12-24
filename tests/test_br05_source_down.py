"""24/12/2026: con Nasdaq fermo i fondamentali SEC si salvano e i dati di mercato diventano MISSING, mai vecchi o zero."""
import json
import shutil
import sys
from pathlib import Path

import pandas as pd
import pytest
import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import enrich_br05_market as br  # noqa: E402

MARKET = ["market_price", "market_cap", "market_data_as_of", "market_data_retrieved_at_utc", "market_data_source",
          "market_data_source_symbol", "market_data_as_of_status", "market_data_status"]


@pytest.fixture
def cur(monkeypatch, tmp_path):
    for n in ("sp500_fundamentals.csv", "sp500_coverage.csv", "status.md", "manifest.json"):
        shutil.copy(ROOT / "data" / "current" / n, tmp_path / n)
    f = pd.read_csv(tmp_path / "sp500_fundamentals.csv", dtype=str, keep_default_na=False)
    f["market_price"], f["market_cap"], f["market_data_status"] = "123.4", "5000000000", "PRESENT"
    f.to_csv(tmp_path / "sp500_fundamentals.csv", index=False)
    m = json.loads((tmp_path / "manifest.json").read_text())
    m["br05_market_enrichment"] = {"updated_at_utc": "2026-12-14T22:43:00+00:00",
                                   "coverage_price_and_market_cap_pct": 99.2}
    (tmp_path / "manifest.json").write_text(json.dumps(m))
    monkeypatch.setattr(br, "DATA_DIR", tmp_path)
    monkeypatch.setattr(br, "FUNDAMENTALS_PATH", tmp_path / "sp500_fundamentals.csv")
    monkeypatch.setattr(br, "COVERAGE_PATH", tmp_path / "sp500_coverage.csv")
    monkeypatch.setattr(br, "STATUS_PATH", tmp_path / "status.md")
    monkeypatch.setattr(br, "MANIFEST_PATH", tmp_path / "manifest.json")
    monkeypatch.setenv("FMP_API_KEY", "prova")
    return tmp_path


def read(cur):
    return pd.read_csv(cur / "sp500_fundamentals.csv", dtype=str, keep_default_na=False)


class Resp:
    def __init__(self, code, payload):
        self.status_code, self._p = code, payload

    def json(self):
        return self._p


def timeout(*a, **k):
    raise requests.exceptions.ReadTimeout()


@pytest.mark.parametrize("getter", [timeout, lambda *a, **k: Resp(503, {}), lambda *a, **k: Resp(200, {"data": None})])
def test_source_down_keeps_sec_and_blanks_market(cur, monkeypatch, getter):
    before = read(cur)
    calls = []

    def spy(self, url, **k):
        calls.append(url)
        return getter()
    monkeypatch.setattr(requests.Session, "get", spy)
    assert br.main() == br.EXIT_SOURCE_DOWN == 75
    after = read(cur)
    assert calls == [br.NASDAQ_URL]                      # una sola richiesta, nessun uso di FMP sull'intero listino
    assert set(after["market_data_status"]) == {"MISSING"}
    assert (after[[c for c in MARKET if c != "market_data_status"]] == "").all().all()   # vuoto: ne' vecchio ne' zero
    sec = [c for c in before.columns if c not in MARKET]
    assert list(after["ticker"]) == list(before["ticker"])
    num = lambda s: pd.to_numeric(s, errors="coerce")
    for c in sec:                                        # stesso valore, anche se la scrittura numerica cambia forma
        same = (before[c] == after[c]) | ((num(before[c]) - num(after[c])).abs() <= num(before[c]).abs() * 1e-12)
        assert same.all(), c
    m = json.loads((cur / "manifest.json").read_text())["br05_market_enrichment"]
    assert m["market_data_status"] == "MISSING" and m["coverage_price_and_market_cap_pct"] == 0.0
    assert m["last_present_at_utc"] == "2026-12-14T22:43:00+00:00"
    assert br.main() == 75                               # seconda settimana ferma: la data dell'ultimo dato buono resta
    m = json.loads((cur / "manifest.json").read_text())["br05_market_enrichment"]
    assert m["last_present_at_utc"] == "2026-12-14T22:43:00+00:00"


def test_source_back_restores_market(cur, monkeypatch):
    monkeypatch.setattr(requests.Session, "get", timeout)
    assert br.main() == 75
    rows = [{"symbol": t.replace(".", "/"), "lastsale": "$10.5", "marketCap": "2000000000"} for t in read(cur)["ticker"]]
    monkeypatch.setattr(requests.Session, "get", lambda *a, **k: Resp(200, {"data": {"rows": rows}}))
    assert br.main() == 0
    assert set(read(cur)["market_data_status"]) == {"PRESENT"}
    m = json.loads((cur / "manifest.json").read_text())["br05_market_enrichment"]
    assert m["market_data_status"] == "PRESENT" and m["last_present_at_utc"] == m["updated_at_utc"]


def test_partial_coverage_still_writes_nothing(cur, monkeypatch):
    raw = (cur / "sp500_fundamentals.csv").read_bytes()
    rows = [{"symbol": "AAPL", "lastsale": "$10.5", "marketCap": "2000000000"}]
    monkeypatch.setattr(br, "fetch_fmp_quote", lambda **k: (None, 429))
    monkeypatch.setattr(requests.Session, "get", lambda *a, **k: Resp(200, {"data": {"rows": rows}}))
    with pytest.raises(SystemExit):
        br.main()
    assert (cur / "sp500_fundamentals.csv").read_bytes() == raw

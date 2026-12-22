"""Test della correzione del 21/12/2026: interruttore sulla fonte prezzi e nessuna sovrascrittura se tutto manca."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import watchlist_prices as wp  # noqa: E402

ROW = [{"date": "2026-12-18", "close": 10.0, "volume": 1.0}]


def test_breaker_stops_after_consecutive_network_errors():
    calls = []

    def fake(sym):
        calls.append(sym)
        return [], "ReadTimeout"

    res = wp.collect([f"T{i}" for i in range(10)], fetch_fn=fake, pause=0)
    assert len(calls) == wp.NET_FAIL_LIMIT
    assert len(res) == 10 and all(not rows for _, rows, _ in res)
    assert res[-1][2] == "fonte irraggiungibile, non interrogata"


def test_breaker_resets_on_success_and_ignores_non_network_errors():
    seq = iter([([], "ReadTimeout"), ([], "ReadTimeout"), (ROW, ""), ([], "HTTP 404"), ([], "ReadTimeout"),
                ([], "ReadTimeout"), (ROW, "")])
    calls = []

    def fake(sym):
        calls.append(sym)
        return next(seq)

    wp.collect([f"T{i}" for i in range(7)], fetch_fn=fake, pause=0)
    assert len(calls) == 7


def test_all_missing_keeps_existing_files(tmp_path, monkeypatch):
    out = tmp_path / "current"
    out.mkdir()
    (out / "watchlist_prices.csv").write_text("ticker,date,close\nADBE,2026-12-16,201.28\n")
    tick = tmp_path / "t.txt"
    tick.write_text("ADBE\nSYF\n")
    monkeypatch.setattr(wp, "OUT_DIR", out)
    monkeypatch.setattr(wp, "TICKERS_FILE", tick)
    monkeypatch.setattr(wp, "fetch", lambda sym: ([], "ReadTimeout"))
    monkeypatch.setattr(wp, "fetch_yahoo", lambda sym: ([], "HTTP 404"))
    monkeypatch.setattr(wp.time, "sleep", lambda s: None)
    assert wp.main() == 1
    assert "201.28" in (out / "watchlist_prices.csv").read_text()


def test_partial_success_writes_files(tmp_path, monkeypatch):
    out = tmp_path / "current"
    tick = tmp_path / "t.txt"
    tick.write_text("ADBE\nSYF\n")
    monkeypatch.setattr(wp, "OUT_DIR", out)
    monkeypatch.setattr(wp, "TICKERS_FILE", tick)
    monkeypatch.setattr(wp, "fetch", lambda sym: (ROW, "") if sym == "ADBE" else ([], "HTTP 404"))
    monkeypatch.setattr(wp, "fetch_yahoo", lambda sym: ([], "risultato vuoto"))
    monkeypatch.setattr(wp.time, "sleep", lambda s: None)
    assert wp.main() == 0
    txt = (out / "watchlist_prices.csv").read_text()
    assert "ADBE,2026-12-18,10.0" in txt and "MISSING (HTTP 404; riserva: risultato vuoto)" in txt

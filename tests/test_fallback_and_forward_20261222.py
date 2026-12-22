"""Test del 22/12/2026: riserva Yahoo, interruttori Nasdaq, revisioni per esercizio, verifica in avanti."""
import datetime as dt
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import early_warning as ew  # noqa: E402
import estimates_snapshot as es  # noqa: E402
import forward_validation as fv  # noqa: E402
import watchlist_prices as wp  # noqa: E402

UTC = dt.timezone.utc
ts = lambda d, h=14, m=30: dt.datetime(2026, 12, d, h, m, tzinfo=UTC).timestamp()


def chart_result(days, closes, adj=None):
    return {"meta": {"gmtoffset": -18000, "currentTradingPeriod": {"regular": {"start": ts(22), "end": ts(22, 21, 0)}}},
            "timestamp": [ts(d) for d in days],
            "indicators": {"quote": [{"close": closes, "volume": [1] * len(days)}], "adjclose": [{"adjclose": adj or closes}]}}


def test_yahoo_drops_session_in_progress_and_keeps_it_after_close():
    r = chart_result([18, 21, 22], [205.09, 202.61, 203.0])
    assert [x["date"] for x in wp.yahoo_rows(r, ts(22, 18))] == ["2026-12-18", "2026-12-21"]
    assert [x["date"] for x in wp.yahoo_rows(r, ts(22, 21, 5))] == ["2026-12-18", "2026-12-21"]
    assert wp.yahoo_rows(r, ts(22, 21, 24))[-1] == {"date": "2026-12-22", "close": 203.0, "volume": 1.0}


def test_yahoo_uses_unadjusted_close_and_skips_null():
    r = chart_result([18, 21], [100.0, None], adj=[98.0, 99.0])
    assert wp.yahoo_rows(r, ts(23)) == [{"date": "2026-12-18", "close": 100.0, "volume": 1.0}]


def test_fallback_only_for_missing_and_source_declared():
    row = [{"date": "2026-12-21", "close": 1.0, "volume": 1.0}]
    asked = []

    def fb(sym):
        asked.append(sym)
        return (row, "") if sym == "B" else ([], "HTTP 404")

    out = wp.fill_from_fallback([("A", row, ""), ("B", [], "ReadTimeout"), ("C", [], "ReadTimeout")], fb, pause=0)
    assert asked == ["B", "C"]
    assert out[0][3] == wp.NASDAQ_SOURCE and out[1][3] == wp.YAHOO_SOURCE
    assert out[2][1] == [] and "ReadTimeout" in out[2][2] and "HTTP 404" in out[2][2]


def test_short_interest_breaker(monkeypatch):
    calls = []

    class Boom:
        def get(self, url, **kw):
            calls.append(url)
            raise TimeoutError

    monkeypatch.setattr(ew, "NQ", Boom())
    monkeypatch.setitem(ew._NQ_STATE, "fails", 0)
    assert all(ew.short_interest(f"T{i}") is None for i in range(8))
    assert len(calls) == ew.NQ_FAIL_LIMIT


def test_estimates_breaker(monkeypatch):
    calls = []

    class Boom:
        def get(self, url, **kw):
            calls.append(url)
            raise TimeoutError

    monkeypatch.setattr(es, "S", Boom())
    monkeypatch.setattr(es.time, "sleep", lambda s: None)
    monkeypatch.setitem(es._NET, "fails", 0)
    for i in range(50):
        es.get(f"u{i}")
    assert len(calls) == es.NET_FAIL_LIMIT and es.source_down()


def test_revision_by_fiscal_year_after_rollover():
    prev = {"fy0_end": "Nov 2026", "fy0_eps": "20.01", "fy1_end": "Nov 2027", "fy1_eps": "22.66"}
    row = {"fy0_end": "Nov 2027", "fy0_eps": 22.87, "fy1_end": "Nov 2028", "fy1_eps": 25.0}
    assert es.revision_pct(row, prev, "fy0") == "0.9"      # non +14,3% (esercizi diversi) e non vuoto
    assert es.revision_pct(row, prev, "fy1") == ""         # esercizio nuovo: nessun confronto possibile
    assert es.revision_pct(row, None, "fy0") == ""


def test_forward_measure_and_missing():
    s = {"2026-11-11": 90.0, "2026-11-12": 100.0, "2026-11-20": 45.0, "2026-12-21": 120.0}
    m = fv.measure(s, fv.BASE, dt.date(2026, 12, 22))
    assert m["base"] == 100.0 and round(m["ret_pct"], 6) == 20.0 and round(m["worst_pct"], 6) == -55.0
    assert fv.measure({"2026-12-01": 1.0}, fv.BASE, dt.date(2026, 12, 22)) == {"status": "MISSING"}
    assert fv.measure({"2026-11-12": 5.0}, fv.BASE, dt.date(2026, 12, 22))["status"] == "FERMO"


def test_forward_delisted_keeps_last_measure():
    prev = [{"ticker": "A", "status": "PRESENT", "base_date": "2026-11-12", "base": "10", "last_date": "2027-01-15",
             "last": "4", "ret_pct": "-60", "worst_pct": "-61"}, {"ticker": "B", "status": "MISSING"}]
    rows = {"A": {"status": "MISSING"}, "B": {"status": "MISSING"}, "C": {"status": "PRESENT", "ret_pct": 1.0}}
    out = fv.carry_forward(rows, prev)
    assert out["A"]["status"] == "FERMO" and out["A"]["ret_pct"] == -60.0
    assert out["B"] == {"status": "MISSING"} and out["C"]["ret_pct"] == 1.0


def test_forward_summary_and_freeze_files():
    rows = {f"T{i}": {"status": "PRESENT", "ret_pct": float(i), "worst_pct": -60.0 if i == 0 else 0.0} for i in range(100)}
    rows["X"] = {"status": "MISSING"}
    s = fv.summarize(rows, ["T99", "T98"], (1.08, 1.00))
    assert s["missing"] == ["X"] and s["queue_mean_pct"] == 98.5 and s["universe_mean_pct"] == 49.5
    assert s["queue_mean_eur_pct"] == round((1.985 * 1.08 - 1) * 100, 1)
    assert s["random_portfolios_beaten_pct"] > 99 and s["universe_crashes"] == 1 and s["queue_crashes"] == []
    import csv
    uni = [r["ticker"] for r in csv.DictReader(open(fv.UNIVERSE))]
    q = [r["ticker"] for r in csv.DictReader(open(fv.QUEUE))]
    assert len(uni) == len(set(uni)) == 504 and len(q) == 10 and set(q) <= set(uni)

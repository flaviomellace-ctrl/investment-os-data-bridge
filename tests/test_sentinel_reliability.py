"""Test delle modifiche del 07/12/2026: calendario NYSE, feed filing SEC, registro del Sentinel."""
import datetime as dt
import importlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import market_calendar as mc  # noqa: E402
import sec_filings_feed as sf  # noqa: E402
import sentinel_log as sl  # noqa: E402

U = dt.timezone.utc


def test_last_closed_session_monday_evening_before_data_ready():
    # Lunedì 07/12/2026 22:52 UTC: lo storico Nasdaq ha ancora venerdì 04/12 (osservato) -> attesa 04/12
    assert mc.last_closed_session(dt.datetime(2026, 12, 7, 22, 52, tzinfo=U)) == dt.date(2026, 12, 4)


def test_last_closed_session_after_data_ready():
    assert mc.last_closed_session(dt.datetime(2026, 12, 8, 2, 59, tzinfo=U)) == dt.date(2026, 12, 4)
    assert mc.last_closed_session(dt.datetime(2026, 12, 8, 3, 0, tzinfo=U)) == dt.date(2026, 12, 7)


def test_weekend_and_holidays():
    assert mc.last_closed_session(dt.datetime(2026, 12, 6, 12, 0, tzinfo=U)) == dt.date(2026, 12, 4)
    # 26/12/2026 sabato, 25/12 festivo -> 24/12
    assert mc.last_closed_session(dt.datetime(2026, 12, 26, 12, 0, tzinfo=U)) == dt.date(2026, 12, 24)
    # Venerdì Santo 2027 (26/03) -> giovedì 25/03
    assert mc.last_closed_session(dt.datetime(2027, 3, 27, 12, 0, tzinfo=U)) == dt.date(2027, 3, 25)


def test_sessions_between():
    assert mc.sessions_between(dt.date(2026, 12, 4), dt.date(2026, 12, 7)) == 1
    assert mc.sessions_between(dt.date(2026, 12, 7), dt.date(2026, 12, 7)) == 0
    assert not mc.covered(dt.date(2028, 1, 3))


def test_classify():
    assert sf.classify("8-K", "4.02,9.01") == "ROSSO"
    assert sf.classify("8-K/A", "5.02") == "ATTENZIONE"
    assert sf.classify("8-K", "2.02,9.01") == "RISULTATI"
    assert sf.classify("10-Q", "") == "RISULTATI"
    assert sf.classify("8-K", "7.01,9.01") == "ALTRO"
    assert sf.classify("SC 13D/A", "") == "ALTRO"
    # nessuna corrispondenza parziale: 12.02 non è 2.02
    assert sf.classify("8-K", "12.02") == "ALTRO"


def test_rows_from_submissions_filters_and_sorts():
    sub = {"filings": {"recent": {
        "form": ["4", "8-K", "10-Q", "8-K"],
        "filingDate": ["2026-12-06", "2026-12-05", "2026-11-01", "2026-12-02"],
        "acceptanceDateTime": ["2026-12-06T10:00:00.000Z", "2026-12-05T16:05:00.000Z",
                               "2026-11-01T09:00:00.000Z", "2026-12-02T08:00:00.000Z"],
        "items": ["", "2.02,9.01", "", "5.02"],
        "accessionNumber": ["0001-26-000004", "0001-26-000003", "0001-26-000002", "0001-26-000001"],
        "primaryDocument": ["f4.xml", "a.htm", "q.htm", "b.htm"],
        "primaryDocDescription": ["", "8-K", "10-Q", "8-K"]}}}
    rows = sf.rows_from_submissions("XYZ", 123, sub, dt.date(2026, 12, 7))
    assert [r["form"] for r in rows] == ["8-K", "8-K"]  # Form 4 escluso, 10-Q fuori finestra
    assert rows[0]["classe"] == "RISULTATI" and rows[1]["classe"] == "ATTENZIONE"
    assert rows[0]["url"] == "https://www.sec.gov/Archives/edgar/data/123/000126000003/a.htm"


def _run_log(tmp_path, monkeypatch, entry):
    monkeypatch.setattr(sl, "LOG", tmp_path / "run_log.jsonl")
    monkeypatch.setenv("SENTINEL_ENTRY", json.dumps(entry) if not isinstance(entry, str) else entry)
    return sl.main()


def test_log_appends_and_never_rewrites(tmp_path, monkeypatch):
    assert _run_log(tmp_path, monkeypatch, {"run_at_utc": "2026-12-07T21:30:00Z", "outcome": "NO_ALERT"}) == 0
    first = (tmp_path / "run_log.jsonl").read_text()
    assert _run_log(tmp_path, monkeypatch, {"run_at_utc": "2026-12-08T21:30:00Z", "outcome": "ALERT"}) == 0
    text = (tmp_path / "run_log.jsonl").read_text()
    assert text.startswith(first) and len(text.splitlines()) == 2


def test_log_rejects_bad_entries(tmp_path, monkeypatch):
    assert _run_log(tmp_path, monkeypatch, {"run_at_utc": "2026-12-08T21:30:00Z", "outcome": "NO_ALERT"}) == 0
    assert _run_log(tmp_path, monkeypatch, {"run_at_utc": "2026-12-07T21:30:00Z", "outcome": "NO_ALERT"}) == 2
    assert _run_log(tmp_path, monkeypatch, {"run_at_utc": "2026-12-09T21:30:00Z", "outcome": "COMPRA"}) == 2
    assert _run_log(tmp_path, monkeypatch, "non json; rm -rf /") == 2
    assert _run_log(tmp_path, monkeypatch, {"outcome": "NO_ALERT"}) == 2
    assert len((tmp_path / "run_log.jsonl").read_text().splitlines()) == 1


def test_health_check_runs_on_repo_data():
    # il modulo esegue il controllo all'import: deve terminare con 0 o 1, mai con un'eccezione
    try:
        importlib.import_module("health_check")
    except SystemExit as exc:
        assert exc.code in (0, 1)

"""24/12/2026: fonte ferma = codice 75 (avviso); ogni altro esito senza dati = 1 (guasto). I file non vengono toccati."""
import sys
from pathlib import Path

import pytest
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import estimates_snapshot as es  # noqa: E402


@pytest.fixture(autouse=True)
def isolate(monkeypatch, tmp_path):
    uni = tmp_path / "u.csv"
    uni.write_text("ticker\n" + "\n".join(f"T{i}" for i in range(40)) + "\n")
    extra = tmp_path / "x.txt"
    extra.write_text("SYF\n")
    monkeypatch.setattr(es, "UNIVERSE", uni)
    monkeypatch.setattr(es, "EXTRA", extra)
    monkeypatch.setattr(es, "ARCH", tmp_path / "arch")
    monkeypatch.setattr(es, "CUR", tmp_path)
    monkeypatch.setattr(es.time, "sleep", lambda s: None)
    monkeypatch.setitem(es._NET, "fails", 0)
    monkeypatch.delenv("EST_LIMIT", raising=False)
    return tmp_path


def test_timeout_is_source_down(monkeypatch, isolate):
    def boom(*a, **k):
        raise requests.exceptions.ReadTimeout()
    monkeypatch.setattr(es.S, "get", boom)
    assert es.main() == es.EXIT_SOURCE_DOWN == 75
    assert not (isolate / "arch").exists()


@pytest.mark.parametrize("code,body", [(403, {}), (200, {"data": None})])
def test_other_failures_stay_red(monkeypatch, isolate, code, body):
    class R:
        status_code = code

        def json(self):
            return body
    monkeypatch.setattr(es.S, "get", lambda *a, **k: R())
    assert es.main() == 1
    assert not (isolate / "arch").exists()

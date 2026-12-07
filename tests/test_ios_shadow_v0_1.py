"""Test minimi della variante ombra IOS v0.1 (ricerca, non produzione)."""
import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src" / "research"))
import ios_shadow_v0_1 as sh  # noqa: E402

ENG = types.SimpleNamespace(NA="NOT_APPLICABLE")


def test_soft_unit_strictly_increasing_bounded_and_equal_in_middle():
    ts = [i / 100 for i in range(-300, 600)]
    vals = [sh.soft_unit(t) for t in ts]
    assert all(b > a for a, b in zip(vals, vals[1:]))
    assert all(0.0 < v < 1.0 for v in vals)
    for t in (0.25, 0.4, 0.5, 0.75):
        assert sh.soft_unit(t) == t


def _row(**kw):
    base = dict(net_debt_to_ocf="", annual_operating_cash_flow="100", operating_lease_liabilities="",
                net_debt_to_ocf_lb="", net_debt_to_ocf_ub="", total_debt_components="",
                long_term_debt_components="", current_debt_components="")
    base.update(kw)
    return base


def test_lease_missing_never_zero():
    out = sh.lease_adjusted_leverage(_row(net_debt_to_ocf="1.0"), 1.0, ENG)
    assert out["value"] is None and out["status"] == "LEASE_MISSING_LEVERAGE_MISSING"
    out = sh.lease_adjusted_leverage(_row(net_debt_to_ocf="4.0"), 4.0, ENG)
    assert out["value"] == 4.0


def test_lease_added_and_threshold_bounds():
    assert sh.lease_adjusted_leverage(_row(operating_lease_liabilities="50"), 1.0, ENG)["value"] == 1.5
    out = sh.lease_adjusted_leverage(_row(operating_lease_liabilities="300", net_debt_to_ocf_lb="1", net_debt_to_ocf_ub="9"), None, ENG)
    assert out["value"] == 4.0 and out["status"] == "LOWER_BOUND_PLUS_LEASE_ABOVE_THRESHOLD"
    out = sh.lease_adjusted_leverage(_row(operating_lease_liabilities="10", net_debt_to_ocf_lb="1", net_debt_to_ocf_ub="9"), None, ENG)
    assert out["value"] is None and out["status"] == "INDETERMINATE_MISSING"
    out = sh.lease_adjusted_leverage(_row(net_debt_to_ocf="NOT_APPLICABLE"), "NOT_APPLICABLE", ENG)
    assert out["value"] == "NOT_APPLICABLE"

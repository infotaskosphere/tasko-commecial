"""GSTR-9C Table 9: interest, late fee, penalty and others sit in the tax columns, split by head."""
import pytest

pytest.importorskip("fastapi")


def test_interest_and_late_fee_are_split_by_tax_head():
    from backend.gst_annual import engine as E, tables as T
    ds = E.build_dataset([], "2025-26")
    ds["gstr3b"] = {"042025": {"has_payment": True, "liability": {}, "paid": {
        "cash": {"iamt": 0, "camt": 0, "samt": 0, "csamt": 0}, "itc": {}, "itc_detail": {},
        "interest": 300.0, "late_fee": 200.0,
        "interest_by": {"iamt": 0, "camt": 100, "samt": 200, "csamt": 0}, "late_fee_by": {"camt": 100, "samt": 100}}}}
    cls = E.classify_purchases(ds)
    g9 = T.build_gstr9(ds, cls, {"total": E.zero()}, {"rule42": E.zero(), "rule43": E.zero()}, {})
    g9c = T.build_gstr9c(ds, g9, cls, {})
    assert (g9c.f("9-interest", "camt"), g9c.f("9-interest", "samt"), g9c.f("9-interest", "txval")) == (100.0, 200.0, 0.0)
    assert (g9c.f("9-latefee", "camt"), g9c.f("9-latefee", "samt")) == (100.0, 100.0)
    # what was paid is split the same way, so interest and late fee never show as un-reconciled
    assert g9c.f("9R", "camt") == 0 and g9c.f("9R", "samt") == 0


def test_late_fee_without_head_data_is_shared_between_cgst_and_sgst():
    from backend.gst_annual import engine as E, tables as T
    ds = E.build_dataset([], "2025-26")
    ds["gstr3b"] = {"042025": {"has_payment": True, "liability": {}, "paid": {
        "cash": {"iamt": 0, "camt": 0, "samt": 0, "csamt": 0}, "itc": {}, "itc_detail": {}, "interest": 50.0, "late_fee": 200.0}}}
    cls = E.classify_purchases(ds)
    g9 = T.build_gstr9(ds, cls, {"total": E.zero()}, {"rule42": E.zero(), "rule43": E.zero()}, {})
    g9c = T.build_gstr9c(ds, g9, cls, {})
    assert (g9c.f("9-latefee", "camt"), g9c.f("9-latefee", "samt")) == (100.0, 100.0)
    assert g9c.f("9-interest", "iamt") == 50.0

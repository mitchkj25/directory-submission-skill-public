from datetime import date
from pathlib import Path

import pytest

from budget_guard import (
    PaidConfig,
    PaidModeError,
    count_attempts,
    decide,
    enabled_from_env,
    load_config,
    preflight,
    qualifies,
    record,
    spent,
)

ROOT = Path(__file__).resolve().parents[1]


def config(**overrides) -> PaidConfig:
    base = PaidConfig(
        enabled=True,
        total_budget_usd=150,
        max_per_listing_usd=60,
        max_submissions=2,
        one_time_only=True,
        min_dr=50,
        require_dofollow=True,
        niches=["ai-tools", "saas", "seo"],
        exclude=["badge_required", "reciprocal_link", "listicle", "pay_per_click"],
        price_drift_tolerance_pct=10,
        approved_domains=["example-dir.com"],
    )
    for key, value in overrides.items():
        setattr(base, key, value)
    return base


def test_example_yaml_defaults_off():
    loaded = load_config(ROOT / "paid-mode" / "paid.example.yml")
    assert loaded.enabled is False
    assert loaded.max_per_listing_usd == 60
    assert loaded.approved_domains == []
    assert loaded.niches == ["ai-tools", "saas", "seo"]


def test_env_toggle_overrides_yaml():
    loaded = load_config(ROOT / "paid-mode" / "paid.example.yml")
    assert enabled_from_env(loaded, {"PAID_MODE": "true"}).enabled is True
    assert enabled_from_env(loaded, {"PAID_MODE": "false"}).enabled is False


def test_paid_mode_off_refuses():
    with pytest.raises(PaidModeError, match="off"):
        preflight(
            config(enabled=False),
            "missing.csv",
            merchant="Example Dir",
            domain="example-dir.com",
            amount=20,
            recurring=False,
            list_price=20,
        )


def test_caps_drift_recurring_and_domain(tmp_path: Path):
    ledger = tmp_path / "ledger.csv"
    cfg = config()
    with pytest.raises(PaidModeError, match="approved list"):
        preflight(cfg, ledger, merchant="Other", domain="other.test", amount=10, recurring=False, list_price=10)
    with pytest.raises(PaidModeError, match="recurring"):
        preflight(cfg, ledger, merchant="Example Dir", domain="example-dir.com", amount=10, recurring=True, list_price=10)
    with pytest.raises(PaidModeError, match="per-listing"):
        preflight(cfg, ledger, merchant="Example Dir", domain="example-dir.com", amount=61, recurring=False, list_price=61)
    with pytest.raises(PaidModeError, match="drifted"):
        preflight(cfg, ledger, merchant="Example Dir", domain="example-dir.com", amount=23, recurring=False, list_price=20)


def test_budget_and_attempt_caps(tmp_path: Path):
    ledger = tmp_path / "ledger.csv"
    record(ledger, merchant="Example Dir", domain="example-dir.com", amount=100, status="charged", order_id="A1")
    record(ledger, merchant="Example Dir", domain="example-dir.com", amount=40, status="approved")
    assert spent(ledger) == 100
    assert count_attempts(ledger) == 2
    with pytest.raises(PaidModeError, match="budget"):
        preflight(config(), ledger, merchant="Example Dir", domain="example-dir.com", amount=60, recurring=False, list_price=60)
    with pytest.raises(PaidModeError, match="submission count"):
        preflight(
            config(total_budget_usd=500),
            ledger,
            merchant="Example Dir",
            domain="example-dir.com",
            amount=10,
            recurring=False,
            list_price=10,
        )


def test_declined_does_not_count_as_spend_or_attempt(tmp_path: Path):
    ledger = tmp_path / "ledger.csv"
    record(ledger, merchant="Example Dir", domain="example-dir.com", amount=40, status="declined")
    assert spent(ledger) == 0
    assert count_attempts(ledger) == 0


def test_human_approval_is_required():
    request = preflight(
        config(),
        "no-file.csv",
        merchant="Example Dir",
        domain="example-dir.com",
        amount=20,
        recurring=False,
        list_price=20,
        link_type="dofollow",
    )
    assert decide(request, None) is False
    assert decide(request, lambda _request: False) is False
    assert decide(request, lambda _request: True) is True
    assert "20.00" in request.summary()


def test_card_data_is_refused(tmp_path: Path):
    with pytest.raises(PaidModeError, match="card"):
        record(
            tmp_path / "ledger.csv",
            merchant="4242424242424242",
            domain="example-dir.com",
            amount=10,
            status="charged",
        )
    with pytest.raises(PaidModeError, match="card"):
        preflight(
            config(),
            tmp_path / "ledger.csv",
            merchant="Example Dir",
            domain="example-dir.com",
            amount=10,
            recurring=False,
            list_price=10,
            link_type="cvv 123",
        )


def test_qualifies_uses_measured_dr_dofollow_niche_and_fresh_price():
    row = {
        "dr": "62",
        "link_type_seen": "dofollow",
        "category_fit": "ai-tools",
        "badge_required": "no",
        "reciprocal_required": "no",
        "notes": "Free path exists.",
    }
    today = date(2026, 12, 14)
    assert qualifies(row, config(), price_usd=40, price_checked_on=date(2026, 12, 1), today=today)
    assert not qualifies(row, config(enabled=False), price_usd=40, price_checked_on=date(2026, 12, 1), today=today)
    assert not qualifies({**row, "dr": ""}, config(), price_usd=40, price_checked_on=date(2026, 12, 1), today=today)
    assert not qualifies({**row, "link_type_seen": "nofollow"}, config(), price_usd=40, price_checked_on=date(2026, 12, 1), today=today)
    assert not qualifies({**row, "category_fit": "local"}, config(), price_usd=40, price_checked_on=date(2026, 12, 1), today=today)
    assert not qualifies({**row, "badge_required": "yes"}, config(), price_usd=40, price_checked_on=date(2026, 12, 1), today=today)
    assert not qualifies(row, config(), price_usd=40, price_checked_on=date(2026, 10, 1), today=today)
    assert not qualifies(row, config(), price_usd=None, price_checked_on=date(2026, 12, 1), today=today)

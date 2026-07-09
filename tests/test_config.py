import pytest

from gckit.config import gc_credentials_from_env, load_settings


def test_load_settings_defaults():
    settings = load_settings(None)
    assert settings["collection"]["min_charge_lead_days"] == 3
    assert settings["collection"]["min_payment_amount"] == 5.00
    assert settings["collection"]["bank_holiday_region"] == "england-and-wales"
    assert settings["email"]["company_name"] == "Your Company Ltd"


def test_load_settings_merges_yaml(tmp_path):
    config_path = tmp_path / "settings.yaml"
    config_path.write_text(
        "collection:\n  min_payment_amount: 10.00\n"
        "email:\n  sender_mailbox: accounts@example.com\n",
        encoding="utf-8",
    )
    settings = load_settings(config_path)
    assert settings["collection"]["min_payment_amount"] == 10.00
    assert settings["collection"]["min_charge_lead_days"] == 3  # untouched default
    assert settings["email"]["sender_mailbox"] == "accounts@example.com"


def test_load_settings_overrides_bank_holiday_region(tmp_path):
    config_path = tmp_path / "settings.yaml"
    config_path.write_text("collection:\n  bank_holiday_region: scotland\n", encoding="utf-8")
    settings = load_settings(config_path)
    assert settings["collection"]["bank_holiday_region"] == "scotland"


def test_gc_credentials_missing_token_raises(monkeypatch):
    monkeypatch.delenv("GC_ACCESS_TOKEN", raising=False)
    with pytest.raises(RuntimeError, match="GC_ACCESS_TOKEN"):
        gc_credentials_from_env()


def test_gc_credentials_defaults_to_sandbox(monkeypatch):
    monkeypatch.setenv("GC_ACCESS_TOKEN", "fake-token")
    monkeypatch.delenv("GC_ENVIRONMENT", raising=False)
    token, environment = gc_credentials_from_env()
    assert token == "fake-token"
    assert environment == "sandbox"


def test_gc_credentials_reads_environment(monkeypatch):
    monkeypatch.setenv("GC_ACCESS_TOKEN", "fake-token")
    monkeypatch.setenv("GC_ENVIRONMENT", "live")
    _, environment = gc_credentials_from_env()
    assert environment == "live"

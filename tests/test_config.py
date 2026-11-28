import pytest
from pydantic import ValidationError

from jobagent.config import ConfigError, Settings, assert_runtime_safety

DB = "postgresql://svc:s3cretpw@db.internal:5432/jobs?sslmode=require"


def make(**kw):
    kw.setdefault("database_url", DB)
    return Settings(_env_file=None, **kw)


def test_defaults_match_charter():
    s = make()
    assert s.timezone == "Asia/Kolkata"
    assert (s.window_start.hour, s.window_start.minute) == (6, 0)
    assert (s.window_end.hour, s.window_end.minute) == (0, 0)
    assert 60 <= s.default_poll_interval_seconds <= 900
    assert s.search_provider == "none"
    assert s.allowed_fetch_schemes == ("https",)
    assert s.hard_stop is False


def test_operating_window_uses_settings():
    from datetime import datetime
    from zoneinfo import ZoneInfo

    s = make()
    assert s.operating_window.contains(datetime(2026, 11, 27, 6, 0, tzinfo=ZoneInfo("Asia/Kolkata")))


def test_env_vars_are_read(monkeypatch):
    monkeypatch.setenv("JOBAGENT_DATABASE_URL", DB)
    monkeypatch.setenv("JOBAGENT_ENV", "staging")
    monkeypatch.setenv("JOBAGENT_DEFAULT_POLL_INTERVAL_SECONDS", "600")
    s = Settings(_env_file=None)
    assert s.env == "staging" and s.default_poll_interval_seconds == 600


def test_database_url_is_required(monkeypatch):
    monkeypatch.delenv("JOBAGENT_DATABASE_URL", raising=False)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


@pytest.mark.parametrize("bad", ["Mars/Olympus", "", "IST"])
def test_bad_timezone_rejected(bad):
    with pytest.raises(ValidationError):
        make(timezone=bad)


@pytest.mark.parametrize("seconds", [0, 59, 86_401])
def test_poll_interval_bounds(seconds):
    with pytest.raises(ValidationError):
        make(default_poll_interval_seconds=seconds)


@pytest.mark.parametrize(
    "bad",
    [
        "owner@example.com\r\nBcc: attacker@evil.test",
        "a@example.com, b@example.com",
        "owner@example.com;x@y.com",
        "no-at-sign",
        "<owner@example.com>",
        "owner @example.com",
    ],
)
def test_recipient_header_injection_rejected(bad):
    with pytest.raises(ValidationError):
        make(owner_recipient_email=bad)


def test_valid_recipient_accepted():
    assert make(owner_recipient_email="owner@example.com").owner_recipient_email == "owner@example.com"


def test_secrets_never_leak_in_repr_or_summary():
    s = make(search_api_key="key-ABCDEFGHIJKLMNOPQRSTUV", email_api_key="mailkey-123456789012345")
    blob = repr(s) + str(s.safe_summary()) + str(s)
    for secret in ("s3cretpw", "ABCDEFGHIJKLMNOPQRSTUV", "mailkey-123456789012345"):
        assert secret not in blob
    assert s.safe_summary()["database_target"] == "db.internal:5432/jobs"


def test_runtime_safety_dev_is_permissive():
    assert_runtime_safety(make(database_url="postgresql://u:p@localhost/db"), environ={})


def test_runtime_safety_prod_collects_all_problems():
    s = make(env="prod", database_url="postgresql://u:p@db/jobs", allowed_fetch_schemes=("https", "http"))
    with pytest.raises(ConfigError) as err:
        assert_runtime_safety(s, environ={})
    msg = str(err.value)
    assert "LANGGRAPH_STRICT_MSGPACK" in msg and "sslmode" in msg and "allowed_fetch_schemes" in msg


def test_runtime_safety_prod_ok():
    assert_runtime_safety(make(env="prod"), environ={"LANGGRAPH_STRICT_MSGPACK": "true"})

import io
import json
import logging

import pytest

from jobagent.logging_setup import configure_logging, trace_id_var
from jobagent.security.redaction import REDACTED, redact, redact_text


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("postgresql://svc:hunter2@db.internal:5432/jobs", "postgresql://[REDACTED]@db.internal:5432/jobs"),
        ("Authorization: Bearer abc123def456ghi", "Authorization: Bearer [REDACTED]"),
        ("key sk-abcdefghijklmnopqrstuv end", "key [REDACTED] end"),
        ("eyJhbGciOi.eyJzdWIiOiIx.SflKxwRJSMeKKF2QT4fw", REDACTED),
        (
            "GET https://api.example.com/v1?api_key=abcd1234efgh&q=1",
            "GET https://api.example.com/v1?api_key=[REDACTED]&q=1",
        ),
        ("sent to owner@example.com ok", "sent to o***@example.com ok"),
        ("nothing sensitive here", "nothing sensitive here"),
    ],
)
def test_redact_text(raw, expected):
    assert redact_text(raw) == expected


def test_redact_nested_structures():
    out = redact(
        {
            "api_key": "x",
            "nested": {"password": "y", "note": "ok", "Authorization": "Bearer zzzzzzzz1111"},
            "items": ["Bearer abcdefgh12345678", 5],
        }
    )
    assert out["api_key"] == REDACTED
    assert out["nested"] == {"password": REDACTED, "note": "ok", "Authorization": REDACTED}
    assert out["items"] == ["Bearer [REDACTED]", 5]


def test_redact_depth_is_bounded():
    deep: dict = {}
    cur = deep
    for _ in range(30):
        cur["a"] = {}
        cur = cur["a"]
    assert "[REDACTED]" in json.dumps(redact(deep))


@pytest.fixture
def log_stream():
    root = logging.getLogger()
    saved_handlers, saved_level = list(root.handlers), root.level
    stream = io.StringIO()
    configure_logging("INFO", stream)
    yield stream
    for h in list(root.handlers):
        root.removeHandler(h)
    for h in saved_handlers:
        root.addHandler(h)
    root.setLevel(saved_level)


def test_json_logs_are_redacted_and_traced(log_stream):
    token = trace_id_var.set("trace-123")
    try:
        logging.getLogger("jobagent.test").info(
            "connecting to %s", "postgresql://u:pw@h/db", extra={"api_key": "zzz", "company": "Acme"}
        )
    finally:
        trace_id_var.reset(token)
    rec = json.loads(log_stream.getvalue().strip())
    assert rec["msg"] == "connecting to postgresql://[REDACTED]@h/db"
    assert rec["trace_id"] == "trace-123"
    assert rec["extra"] == {"api_key": REDACTED, "company": "Acme"}


def test_exception_text_is_redacted(log_stream):
    try:
        raise RuntimeError("upstream said Bearer abcdefghijklmnop1234")
    except RuntimeError:
        logging.getLogger("jobagent.test").exception("call failed")
    rec = json.loads(log_stream.getvalue().strip())
    assert "abcdefghijklmnop1234" not in rec["exc"]
    assert "Bearer [REDACTED]" in rec["exc"]

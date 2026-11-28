"""Shared constants, validation patterns and the base model.

Regexes here are mirrored in the SQL CHECK constraints; tests/test_schema.py verifies parity.
"""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, ConfigDict

NOT_SPECIFIED = "Not specified in the posting"
SNIPPET_ONLY_LABEL = "Snippet only - complete description not retrieved"
USAGE_NOT_SPECIFIED = "Usage detail not specified in the posting"

DOMAIN_RE = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$")
HTTPS_URL_RE = re.compile(r"^https://[^\s/@?#]+([/?#][^\s]*)?$")
HTTP_OR_HTTPS_URL_RE = re.compile(r"^https?://[^\s/@?#]+([/?#][^\s]*)?$")


class DomainModel(BaseModel):
    """Strict base: unknown fields are rejected, assignments are re-validated.

    String whitespace is NOT stripped globally because raw job descriptions must stay verbatim.
    """

    model_config = ConfigDict(extra="forbid", validate_assignment=True)


def display(value: Any) -> str:
    """Render an optional field for reports. Missing data is labelled, never guessed."""
    if value is None:
        return NOT_SPECIFIED
    if isinstance(value, str) and not value.strip():
        return NOT_SPECIFIED
    if isinstance(value, list | tuple | set) and not value:
        return NOT_SPECIFIED
    return str(value)

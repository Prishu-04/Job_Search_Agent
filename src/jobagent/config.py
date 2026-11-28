"""Typed configuration. Secrets are SecretStr and are never printed; see safe_summary()."""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from datetime import time
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from jobagent.window import OperatingWindow

# Deliberately strict ASCII pattern: no whitespace, no CR/LF, no list separators (header injection).
_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+'-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")


class ConfigError(RuntimeError):
    """Raised when the runtime configuration is unsafe for the selected environment."""


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="JOBAGENT_", env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    # --- runtime
    env: Literal["dev", "staging", "prod"] = "dev"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    hard_stop: bool = False

    # --- database
    database_url: SecretStr

    # --- schedule (defaults are reversible decisions D-004 / D-005)
    timezone: str = "Asia/Kolkata"
    window_start: time = time(6, 0)
    window_end: time = time(0, 0)
    default_poll_interval_seconds: int = Field(default=720, ge=60, le=86_400)  # 12 min
    catchup_overlap_minutes: int = Field(default=30, ge=0, le=1_440)

    # --- delivery
    owner_recipient_email: str | None = None
    email_provider: str | None = None
    email_api_key: SecretStr | None = None
    # Placeholder: the real limit depends on the email provider chosen in Stage 7 (NOT verified).
    max_attachment_bytes: int = Field(default=10_000_000, ge=100_000, le=100_000_000)

    # --- LLM runtime (no defaults: provider and model names are not chosen or verified yet)
    llm_provider: str | None = None
    llm_model_supervisor: str | None = None
    llm_model_specialist: str | None = None
    llm_api_key: SecretStr | None = None

    # --- discovery search
    search_provider: Literal["none", "brave"] = "none"
    search_api_key: SecretStr | None = None
    search_max_requests_per_day: int = Field(default=30, ge=0, le=100_000)
    search_monthly_budget_usd: Decimal = Field(default=Decimal("0"), ge=0)

    # --- fetch policy
    allowed_fetch_schemes: tuple[str, ...] = ("https",)
    http_timeout_seconds: float = Field(default=20.0, gt=0, le=120)
    max_response_bytes: int = Field(default=5_000_000, ge=10_000, le=100_000_000)

    # --- artifacts
    artifact_store: Literal["local", "s3"] = "local"
    artifact_local_dir: Path = Path("artifacts")

    @field_validator("timezone")
    @classmethod
    def _valid_timezone(cls, v: str) -> str:
        try:
            ZoneInfo(v)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(f"unknown IANA timezone: {v!r}") from exc
        return v

    @field_validator("owner_recipient_email")
    @classmethod
    def _valid_recipient(cls, v: str | None) -> str | None:
        if v is None or v == "":
            return None
        if not _EMAIL_RE.fullmatch(v) or len(v) > 254:
            raise ValueError("owner_recipient_email is not a single plain ASCII address")
        return v

    @field_validator("allowed_fetch_schemes")
    @classmethod
    def _schemes_ok(cls, v: tuple[str, ...]) -> tuple[str, ...]:
        if not v or any(s not in {"https", "http"} for s in v):
            raise ValueError("allowed_fetch_schemes may contain only 'https' and/or 'http'")
        return v

    @property
    def operating_window(self) -> OperatingWindow:
        return OperatingWindow(ZoneInfo(self.timezone), self.window_start, self.window_end)

    def safe_summary(self) -> dict[str, Any]:
        """Dump for logs/diagnostics: secrets masked, database URL reduced to host/db."""
        out: dict[str, Any] = {}
        for name, value in self.model_dump().items():
            out[name] = "[SET]" if isinstance(value, SecretStr) and value else value
        for name in ("database_url", "email_api_key", "llm_api_key", "search_api_key"):
            raw = getattr(self, name)
            out[name] = "[SET]" if raw is not None and raw.get_secret_value() else "[UNSET]"
        parts = urlsplit(self.database_url.get_secret_value())
        out["database_target"] = f"{parts.hostname}:{parts.port or ''}{parts.path}"
        return out


def assert_runtime_safety(settings: Settings, environ: Mapping[str, str] | None = None) -> None:
    """Refuse to start staging/prod with unsafe settings. Collects every problem, then raises once."""
    env = os.environ if environ is None else environ
    if settings.env == "dev":
        return
    problems: list[str] = []
    if env.get("LANGGRAPH_STRICT_MSGPACK", "").lower() != "true":
        problems.append(
            "LANGGRAPH_STRICT_MSGPACK must be 'true' (restricts checkpoint deserialization so a "
            "compromised database cannot execute code)"
        )
    query = parse_qs(urlsplit(settings.database_url.get_secret_value()).query)
    sslmode = (query.get("sslmode") or [""])[0]
    if sslmode not in {"require", "verify-ca", "verify-full"}:
        problems.append("database_url must set sslmode=require (or verify-ca / verify-full)")
    if settings.allowed_fetch_schemes != ("https",):
        problems.append("allowed_fetch_schemes must be exactly ('https',) outside dev")
    if problems:
        raise ConfigError("unsafe configuration: " + "; ".join(problems))

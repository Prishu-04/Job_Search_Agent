from __future__ import annotations

from uuid import UUID

from pydantic import AwareDatetime, Field, field_validator

from jobagent.domain.common import DOMAIN_RE, HTTP_OR_HTTPS_URL_RE, DomainModel
from jobagent.domain.enums import VerificationStatus


class CompanyRecord(DomainModel):
    id: UUID | None = None
    canonical_name: str = Field(min_length=1, max_length=300)
    aliases: list[str] = Field(default_factory=list)
    official_domain: str
    industry_category: str | None = None
    countries: list[str] = Field(default_factory=list)
    evidence_url: str
    discovered_at: AwareDatetime
    verification_status: VerificationStatus = VerificationStatus.UNVERIFIED
    confidence: float = Field(ge=0.0, le=1.0)

    @field_validator("official_domain", mode="before")
    @classmethod
    def _normalise_domain(cls, v: object) -> object:
        if isinstance(v, str):
            v = v.strip().lower().rstrip(".")
        return v

    @field_validator("official_domain")
    @classmethod
    def _domain_ok(cls, v: str) -> str:
        if len(v) > 253 or not DOMAIN_RE.fullmatch(v):
            raise ValueError("official_domain must be a bare lowercase hostname (no scheme/path/port)")
        return v

    @field_validator("evidence_url")
    @classmethod
    def _evidence_ok(cls, v: str) -> str:
        if not HTTP_OR_HTTPS_URL_RE.fullmatch(v):
            raise ValueError("evidence_url must be an http(s) URL without credentials")
        return v

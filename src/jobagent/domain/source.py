from __future__ import annotations

from uuid import UUID

from pydantic import AwareDatetime, Field, field_validator, model_validator

from jobagent.domain.common import HTTPS_URL_RE, DomainModel
from jobagent.domain.enums import (
    AccessMethod,
    AtsVendor,
    RiskLevel,
    SourceStatus,
    VerificationStatus,
)


class RecruitmentSource(DomainModel):
    id: UUID | None = None
    company_id: UUID
    careers_url: str
    ats_vendor: AtsVendor = AtsVendor.UNKNOWN
    access_method: AccessMethod
    endpoint_url: str | None = None
    status: SourceStatus = SourceStatus.CANDIDATE
    verification_status: VerificationStatus = VerificationStatus.UNVERIFIED
    verified_at: AwareDatetime | None = None
    risk_level: RiskLevel = RiskLevel.LOW
    approval_id: UUID | None = None
    terms_url: str | None = None
    terms_checked_at: AwareDatetime | None = None
    compliance_notes: str | None = None
    polling_interval_seconds: int = Field(default=720, ge=60, le=86_400)
    last_success_at: AwareDatetime | None = None
    last_error: str | None = None
    coverage_notes: str | None = None
    next_review_at: AwareDatetime | None = None

    @field_validator("careers_url", "endpoint_url")
    @classmethod
    def _https_only(cls, v: str | None) -> str | None:
        if v is not None and not HTTPS_URL_RE.fullmatch(v):
            raise ValueError("source URLs must be https:// without embedded credentials")
        return v

    @model_validator(mode="after")
    def _mirror_db_rules(self) -> RecruitmentSource:
        if self.status is SourceStatus.ENABLED and (
            self.verification_status is not VerificationStatus.VERIFIED or self.verified_at is None
        ):
            raise ValueError("a source can only be enabled after verification")
        if self.access_method is AccessMethod.BROWSER and self.risk_level is not RiskLevel.HIGH:
            raise ValueError("browser access is always high risk")
        if self.status is SourceStatus.ENABLED and self.risk_level is RiskLevel.HIGH and self.approval_id is None:
            raise ValueError("enabling a high-risk source requires an approval id")
        return self

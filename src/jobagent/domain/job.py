from __future__ import annotations

from uuid import UUID

from pydantic import AwareDatetime, Field, field_validator, model_validator

from jobagent.domain.common import (
    HTTP_OR_HTTPS_URL_RE,
    SNIPPET_ONLY_LABEL,
    DomainModel,
)
from jobagent.domain.enums import DescriptionCompleteness, JobEventType, JobStatus, WorkMode


class JobPosting(DomainModel):
    """Normalised posting as captured from one source. `None` always means 'not stated'."""

    id: UUID | None = None
    source_id: UUID
    company_id: UUID
    source_job_id: str = Field(min_length=1, max_length=500)
    requisition_id: str | None = None
    title: str = Field(min_length=1)  # exact published title, never rewritten
    location_raw: str | None = None
    country: str | None = None
    work_mode: WorkMode | None = None
    employment_type: str | None = None
    seniority: str | None = None
    source_url: str
    apply_url: str | None = None
    status: JobStatus = JobStatus.OPEN
    published_at: AwareDatetime | None = None
    source_updated_at: AwareDatetime | None = None
    retrieved_at: AwareDatetime
    description_completeness: DescriptionCompleteness
    raw_description: str = Field(min_length=1)  # verbatim; never stripped or rewritten

    @field_validator("source_url", "apply_url")
    @classmethod
    def _url_ok(cls, v: str | None) -> str | None:
        if v is not None and not HTTP_OR_HTTPS_URL_RE.fullmatch(v):
            raise ValueError("URL must be http(s) without embedded credentials")
        return v

    @property
    def completeness_label(self) -> str | None:
        """Label that MUST be shown next to the description when it is only a snippet."""
        if self.description_completeness is DescriptionCompleteness.SNIPPET_ONLY:
            return SNIPPET_ONLY_LABEL
        return None


class JobEvent(DomainModel):
    job_id: UUID
    event_type: JobEventType
    changed_fields: list[str] = Field(default_factory=list)
    material: bool = False

    @model_validator(mode="after")
    def _updated_lists_changes(self) -> JobEvent:
        if self.event_type is JobEventType.UPDATED and not self.changed_fields:
            raise ValueError("an 'updated' event must list the changed fields")
        return self

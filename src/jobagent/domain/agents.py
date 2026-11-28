"""Typed contracts between the supervisor and its specialists (full behaviour arrives in Stage 8)."""

from __future__ import annotations

from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import Field

from jobagent.domain.common import DOMAIN_RE, HTTP_OR_HTTPS_URL_RE, DomainModel
from jobagent.domain.enums import AccessMethod, AgentRole, AtsVendor, RunStatus


class Budget(DomainModel):
    """Hard ceilings enforced by the tool dispatcher, not by the model's good intentions."""

    max_tool_calls: int = Field(default=25, gt=0, le=500)
    max_seconds: int = Field(default=300, gt=0, le=3600)
    max_llm_tokens: int | None = Field(default=None, gt=0)
    max_cost_usd: Decimal | None = Field(default=None, gt=0)


class TraceContext(DomainModel):
    trace_id: UUID
    run_id: UUID
    parent_run_id: UUID | None = None
    cycle_id: UUID | None = None
    role: AgentRole


class AgentTask(DomainModel):
    trace: TraceContext
    objective: str = Field(min_length=1, max_length=2000)
    inputs: dict[str, Any] = Field(default_factory=dict)
    budget: Budget = Field(default_factory=Budget)


class CompanyCandidate(DomainModel):
    kind: Literal["company"] = "company"
    name: str = Field(min_length=1, max_length=300)
    domain: str = Field(pattern=DOMAIN_RE.pattern, max_length=253)
    evidence_url: str = Field(pattern=HTTP_OR_HTTPS_URL_RE.pattern)
    industry_category: str | None = None
    confidence: float = Field(ge=0.0, le=1.0)


class SourceCandidate(DomainModel):
    kind: Literal["source"] = "source"
    company_domain: str = Field(pattern=DOMAIN_RE.pattern, max_length=253)
    careers_url: str = Field(pattern=r"^https://[^\s/@?#]+([/?#][^\s]*)?$")
    ats_vendor: AtsVendor = AtsVendor.UNKNOWN
    access_method: AccessMethod
    endpoint_url: str | None = Field(default=None, pattern=r"^https://[^\s/@?#]+([/?#][^\s]*)?$")
    evidence_url: str = Field(pattern=HTTP_OR_HTTPS_URL_RE.pattern)
    confidence: float = Field(ge=0.0, le=1.0)


Proposal = Annotated[CompanyCandidate | SourceCandidate, Field(discriminator="kind")]


class AgentResult(DomainModel):
    trace: TraceContext
    status: RunStatus
    summary: str = ""
    proposals: list[Proposal] = Field(default_factory=list)
    outputs: dict[str, Any] = Field(default_factory=dict)
    errors: list[str] = Field(default_factory=list)

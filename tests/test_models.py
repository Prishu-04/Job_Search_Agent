from datetime import UTC, datetime
from uuid import uuid4

import pytest
from pydantic import TypeAdapter, ValidationError

from jobagent.domain.agents import AgentResult, Budget, Proposal, SourceCandidate, TraceContext
from jobagent.domain.common import NOT_SPECIFIED, SNIPPET_ONLY_LABEL, USAGE_NOT_SPECIFIED, display
from jobagent.domain.company import CompanyRecord
from jobagent.domain.enums import (
    AccessMethod,
    AgentRole,
    DescriptionCompleteness,
    JobEventType,
    Provenance,
    RequirementLevel,
    RiskLevel,
    RunStatus,
    SkillCategory,
    SourceStatus,
    VerificationStatus,
)
from jobagent.domain.hashing import MATERIAL_FIELDS, changed_material_fields, compute_content_hash
from jobagent.domain.job import JobEvent, JobPosting
from jobagent.domain.skills import SkillRecord, evidence_is_verbatim
from jobagent.domain.source import RecruitmentSource

NOW = datetime(2026, 11, 27, 12, 0, tzinfo=UTC)


def company(**kw):
    base = dict(
        canonical_name="Acme Robotics",
        official_domain="acme.example.com",
        evidence_url="https://acme.example.com/about",
        discovered_at=NOW,
        confidence=0.8,
    )
    base.update(kw)
    return CompanyRecord(**base)


# ---- company ------------------------------------------------------------------------------------


def test_company_domain_is_normalised():
    assert company(official_domain="  Acme.Example.COM. ").official_domain == "acme.example.com"


@pytest.mark.parametrize(
    "bad",
    [
        "https://acme.example.com",
        "acme.example.com/jobs",
        "acme.example.com:443",
        "user@acme.example.com",
        "localhost",
        "a..com",
    ],
)
def test_company_domain_rejects_non_hostnames(bad):
    with pytest.raises(ValidationError):
        company(official_domain=bad)


def test_company_rejects_naive_datetime_bad_confidence_and_extra_fields():
    with pytest.raises(ValidationError):
        company(discovered_at=datetime(2026, 1, 1))
    with pytest.raises(ValidationError):
        company(confidence=1.5)
    with pytest.raises(ValidationError):
        company(surprise="field")


# ---- source -------------------------------------------------------------------------------------


def source(**kw):
    base = dict(
        company_id=uuid4(),
        careers_url="https://careers.acme.example.com",
        access_method=AccessMethod.PUBLIC_ATS_API,
    )
    base.update(kw)
    return RecruitmentSource(**base)


def test_source_requires_https_and_no_credentials():
    with pytest.raises(ValidationError):
        source(careers_url="http://careers.acme.example.com")
    with pytest.raises(ValidationError):
        source(endpoint_url="https://user:pw@api.example.com/jobs")


def test_source_cannot_be_enabled_unverified():
    with pytest.raises(ValidationError):
        source(status=SourceStatus.ENABLED)


def test_source_enabled_when_verified():
    s = source(status=SourceStatus.ENABLED, verification_status=VerificationStatus.VERIFIED, verified_at=NOW)
    assert s.status is SourceStatus.ENABLED


def test_browser_source_is_high_risk_and_needs_approval():
    with pytest.raises(ValidationError):
        source(access_method=AccessMethod.BROWSER, risk_level=RiskLevel.LOW)
    with pytest.raises(ValidationError):
        source(
            access_method=AccessMethod.BROWSER,
            risk_level=RiskLevel.HIGH,
            status=SourceStatus.ENABLED,
            verification_status=VerificationStatus.VERIFIED,
            verified_at=NOW,
        )
    ok = source(
        access_method=AccessMethod.BROWSER,
        risk_level=RiskLevel.HIGH,
        status=SourceStatus.ENABLED,
        verification_status=VerificationStatus.VERIFIED,
        verified_at=NOW,
        approval_id=uuid4(),
    )
    assert ok.risk_level is RiskLevel.HIGH


def test_source_polling_interval_bounds():
    with pytest.raises(ValidationError):
        source(polling_interval_seconds=10)


# ---- job ----------------------------------------------------------------------------------------


def posting(**kw):
    base = dict(
        source_id=uuid4(),
        company_id=uuid4(),
        source_job_id="123",
        title="Senior Backend Engineer (Payments)",
        source_url="https://careers.acme.example.com/jobs/123",
        retrieved_at=NOW,
        description_completeness=DescriptionCompleteness.COMPLETE,
        raw_description="  Verbatim text with trailing spaces   \n",
    )
    base.update(kw)
    return JobPosting(**base)


def test_raw_description_and_title_are_never_rewritten():
    p = posting()
    assert p.raw_description == "  Verbatim text with trailing spaces   \n"
    assert p.title == "Senior Backend Engineer (Payments)"
    assert p.completeness_label is None


def test_snippet_must_be_labelled():
    p = posting(description_completeness=DescriptionCompleteness.SNIPPET_ONLY)
    assert p.completeness_label == SNIPPET_ONLY_LABEL


def test_display_marks_missing_values():
    assert display(None) == NOT_SPECIFIED
    assert display("   ") == NOT_SPECIFIED
    assert display([]) == NOT_SPECIFIED
    assert display("Hybrid") == "Hybrid"


def test_updated_event_must_list_changed_fields():
    with pytest.raises(ValidationError):
        JobEvent(job_id=uuid4(), event_type=JobEventType.UPDATED)
    assert JobEvent(job_id=uuid4(), event_type=JobEventType.UPDATED, changed_fields=["title"]).material is False


# ---- skills -------------------------------------------------------------------------------------


def skill(**kw):
    base = dict(
        name="PostgreSQL",
        category=SkillCategory.DATABASE_STORAGE,
        requirement_level=RequirementLevel.REQUIRED,
        provenance=Provenance.EXPLICIT,
        evidence_quote="Strong experience with PostgreSQL",
        evidence_section="Requirements",
        confidence=0.95,
    )
    base.update(kw)
    return SkillRecord(**base)


def test_explicit_skill_is_an_employer_requirement_and_usage_defaults_to_not_specified():
    s = skill()
    assert s.is_employer_requirement is True
    assert s.usage_description == USAGE_NOT_SPECIFIED


def test_explicit_skill_needs_quote_and_section():
    with pytest.raises(ValidationError):
        skill(evidence_quote=None)
    with pytest.raises(ValidationError):
        skill(evidence_quote="   ")
    with pytest.raises(ValidationError):
        skill(evidence_section=None)


def test_inferred_skill_is_never_a_requirement():
    s = skill(
        provenance=Provenance.INFERRED,
        requirement_level=RequirementLevel.UNCLEAR,
        evidence_quote=None,
        evidence_section=None,
        agent_note="Agent note: the posting says 'data pipelines'; a warehouse may be involved (not stated).",
        confidence=0.3,
    )
    assert s.is_employer_requirement is False


@pytest.mark.parametrize(
    "overrides",
    [
        dict(requirement_level=RequirementLevel.REQUIRED),  # inferred but claims 'required'
        dict(agent_note=None),  # inferred without an agent note
        dict(years_explicit=5),  # inferred with invented years
        dict(proficiency_explicit="expert"),
    ],
)
def test_inferred_skill_rules(overrides):
    base = dict(
        provenance=Provenance.INFERRED,
        requirement_level=RequirementLevel.UNCLEAR,
        evidence_quote=None,
        evidence_section=None,
        agent_note="Agent note: interpretation.",
        confidence=0.3,
    )
    base.update(overrides)
    with pytest.raises(ValidationError):
        skill(**base)


def test_mentioned_explicit_skill_is_not_a_requirement():
    assert skill(requirement_level=RequirementLevel.MENTIONED).is_employer_requirement is False


DESC = "We use “Apache Kafka” for events.\nStrong experience   with PostgreSQL – required."


def test_evidence_must_appear_in_source_text():
    assert evidence_is_verbatim(skill(evidence_quote="Strong experience with PostgreSQL - required"), DESC)
    assert evidence_is_verbatim(skill(name="Kafka", evidence_quote='We use "Apache Kafka" for events.'), DESC)
    assert not evidence_is_verbatim(skill(evidence_quote="Expert in Oracle RAC"), DESC)


# ---- hashing ------------------------------------------------------------------------------------


def test_hash_ignores_whitespace_and_nbsp_but_not_content():
    a = compute_content_hash({"title": "Engineer", "raw_description": "Build  things.\n"})
    b = compute_content_hash({"title": "Engineer", "raw_description": "Build things."})
    c = compute_content_hash({"title": "Engineer", "raw_description": "Build other things."})
    assert a == b and a != c and len(a) == 64


def test_hash_ignores_non_material_keys_and_lists_changes():
    old = {"title": "Engineer", "raw_description": "A", "views": "10"}
    new = {"title": "Engineer", "raw_description": "B", "views": "99"}
    assert compute_content_hash(old) != compute_content_hash(new)
    assert changed_material_fields(old, new) == ["raw_description"]
    assert set(MATERIAL_FIELDS) >= {"title", "raw_description", "apply_url"}


# ---- agent contracts ----------------------------------------------------------------------------


def test_proposal_union_is_discriminated_and_strict():
    adapter = TypeAdapter(Proposal)
    p = adapter.validate_python(
        {
            "kind": "company",
            "name": "Acme",
            "domain": "acme.example.com",
            "evidence_url": "https://acme.example.com",
            "confidence": 0.7,
        }
    )
    assert p.kind == "company"
    with pytest.raises(ValidationError):
        SourceCandidate(
            company_domain="acme.example.com",
            careers_url="https://careers.acme.example.com",
            access_method=AccessMethod.PUBLIC_ATS_API,
            endpoint_url="http://insecure.example.com/jobs",
            evidence_url="https://acme.example.com/careers",
            confidence=0.5,
        )


def test_budget_has_hard_bounds_and_result_round_trips():
    with pytest.raises(ValidationError):
        Budget(max_tool_calls=0)
    with pytest.raises(ValidationError):
        Budget(max_seconds=99_999)
    trace = TraceContext(trace_id=uuid4(), run_id=uuid4(), role=AgentRole.COMPANY_DISCOVERY)
    r = AgentResult(trace=trace, status=RunStatus.SUCCEEDED, summary="ok")
    assert AgentResult.model_validate_json(r.model_dump_json()) == r

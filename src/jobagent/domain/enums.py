"""Closed vocabularies. Each must match the matching CHECK constraint in migrations/versions/0001_initial.sql
(tests/test_schema.py fails if they drift)."""

from __future__ import annotations

from enum import StrEnum


class VerificationStatus(StrEnum):
    UNVERIFIED = "unverified"
    VERIFIED = "verified"
    REJECTED = "rejected"
    NEEDS_REVIEW = "needs_review"


class SourceStatus(StrEnum):
    CANDIDATE = "candidate"
    VERIFIED = "verified"
    ENABLED = "enabled"
    PAUSED = "paused"
    UNSUPPORTED = "unsupported"  # no permitted access method; never attempted
    PROHIBITED = "prohibited"  # terms or technical controls forbid automated access
    ERROR = "error"


class AccessMethod(StrEnum):
    PUBLIC_ATS_API = "public_ats_api"
    OFFICIAL_FEED = "official_feed"
    DOCUMENTED_API = "documented_api"
    AGGREGATOR_API = "aggregator_api"  # discovery only; verify against the employer/ATS posting
    ALERT_EMAIL = "alert_email"  # user-authorised mailbox/label only
    CAREER_PAGE_HTML = "career_page_html"  # only where terms and robots allow
    BROWSER = "browser"  # always high risk; needs human approval


class RiskLevel(StrEnum):
    LOW = "low"
    HIGH = "high"


class AtsVendor(StrEnum):
    GREENHOUSE = "greenhouse"
    LEVER = "lever"
    ASHBY = "ashby"
    WORKDAY = "workday"
    SMARTRECRUITERS = "smartrecruiters"
    ICIMS = "icims"
    ORACLE_TALEO = "oracle_taleo"
    SAP_SUCCESSFACTORS = "sap_successfactors"
    WORKABLE = "workable"
    BAMBOOHR = "bamboohr"
    CUSTOM = "custom"
    UNKNOWN = "unknown"


class JobStatus(StrEnum):
    OPEN = "open"
    CLOSED = "closed"


class JobEventType(StrEnum):
    NEW = "new"
    UPDATED = "updated"
    REPOSTED = "reposted"
    CLOSED = "closed"
    UNCHANGED = "unchanged"


class WorkMode(StrEnum):
    REMOTE = "remote"
    HYBRID = "hybrid"
    ONSITE = "onsite"


class DescriptionCompleteness(StrEnum):
    COMPLETE = "complete"
    SNIPPET_ONLY = "snippet_only"


class RequirementLevel(StrEnum):
    REQUIRED = "required"
    PREFERRED = "preferred"
    BONUS = "bonus"
    MENTIONED = "mentioned"
    UNCLEAR = "unclear"


class Provenance(StrEnum):
    EXPLICIT = "explicit"
    INFERRED = "inferred"


class SkillCategory(StrEnum):
    PROGRAMMING_LANGUAGE = "programming_language"
    BACKEND_FRAMEWORK_RUNTIME = "backend_framework_runtime"
    API_DESIGN = "api_design"
    ARCHITECTURE = "architecture"
    DATABASE_STORAGE = "database_storage"
    AI_ML = "ai_ml"
    GENAI_LLM = "genai_llm"
    MLOPS = "mlops"
    FRONTEND = "frontend"
    MOBILE = "mobile"
    CLOUD = "cloud"
    NETWORKING_IAM_INFRA = "networking_iam_infra"
    DEVOPS_CICD = "devops_cicd"
    OBSERVABILITY = "observability"
    MESSAGING_STREAMING = "messaging_streaming"
    DATA_ENGINEERING = "data_engineering"
    TESTING_QUALITY = "testing_quality"
    SECURITY_PRACTICE = "security_practice"
    DEVELOPER_TOOLS = "developer_tools"
    DOMAIN_TOOL = "domain_tool"
    OTHER = "other"


class AgentRole(StrEnum):
    SUPERVISOR = "supervisor"
    COMPANY_DISCOVERY = "company_discovery"
    SOURCE_DISCOVERY = "source_discovery"
    JOB_COLLECTION = "job_collection"
    JOB_INTELLIGENCE = "job_intelligence"
    VERIFICATION = "verification"
    REPORTING = "reporting"
    DELIVERY = "delivery"


class RunStatus(StrEnum):
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"
    BUDGET_EXCEEDED = "budget_exceeded"
    KILLED = "killed"

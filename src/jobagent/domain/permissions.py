"""Agent tool permission matrix (deterministic; enforced by the tool dispatcher from Stage 8).

Design rules, each pinned by tests/test_permissions.py:
  1. Default deny: a role may call only tools listed for it.
  2. JOB_INTELLIGENCE reads untrusted job text and therefore holds NO network, registry-write or
     delivery tools. A prompt injection in a posting can corrupt that agent's output, nothing more.
  3. Only DELIVERY may enqueue email, and enqueueing writes an outbox row; sending is done by the
     deterministic outbox worker, never by a model.
  4. Privileged actions (PrivilegedAction) are not tools at all. No role holds them.
"""

from __future__ import annotations

from enum import StrEnum
from types import MappingProxyType

from jobagent.domain.enums import AgentRole


class ToolName(StrEnum):
    # read-only
    READ_REGISTRY = "read_registry"
    READ_STATUS = "read_status"
    READ_DELIVERY_STATUS = "read_delivery_status"
    READ_MEMORY = "read_memory"
    # network (all pass through the URL policy: scheme/domain allowlist, SSRF guard, size and time caps)
    WEB_SEARCH = "web_search"
    FETCH_PUBLIC_URL = "fetch_public_url"
    PROBE_SOURCE_ENDPOINT = "probe_source_endpoint"
    FETCH_SOURCE_JOBS = "fetch_source_jobs"
    # proposals / bounded writes
    PROPOSE_COMPANY = "propose_company"
    PROPOSE_SOURCE = "propose_source"
    WRITE_MEMORY = "write_memory"
    PAUSE_SOURCE = "pause_source"  # can only move a source toward safer states
    REQUEST_TARGETED_RETRY = "request_targeted_retry"
    REQUEST_APPROVAL = "request_approval"
    # compute
    EXTRACT_JOB_FIELDS = "extract_job_fields"
    EXTRACT_SKILLS = "extract_skills"
    VERIFY_EVIDENCE = "verify_evidence"
    CHECK_DUPLICATES = "check_duplicates"
    # orchestration / output
    DELEGATE = "delegate"
    ENQUEUE_PDF = "enqueue_pdf"
    ENQUEUE_EMAIL = "enqueue_email"


class PrivilegedAction(StrEnum):
    """Exist only inside deterministic services or human-run admin commands."""

    SEND_EMAIL = "send_email"
    SET_RECIPIENT = "set_recipient"
    CHANGE_POLICY = "change_policy"
    ENABLE_SOURCE = "enable_source"
    DELETE_DATA = "delete_data"
    READ_OR_WRITE_SECRET = "read_or_write_secret"  # noqa: S105 (an action name, not a credential)
    RELEASE_KILL_SWITCH = "release_kill_switch"
    DECIDE_APPROVAL = "decide_approval"


T = ToolName
R = AgentRole

_MATRIX: dict[AgentRole, frozenset[ToolName]] = {
    R.SUPERVISOR: frozenset(
        {
            T.DELEGATE,
            T.READ_STATUS,
            T.READ_REGISTRY,
            T.READ_MEMORY,
            T.WRITE_MEMORY,
            T.REQUEST_TARGETED_RETRY,
            T.REQUEST_APPROVAL,
            T.PAUSE_SOURCE,
        }
    ),
    R.COMPANY_DISCOVERY: frozenset(
        {T.WEB_SEARCH, T.FETCH_PUBLIC_URL, T.PROPOSE_COMPANY, T.READ_REGISTRY, T.READ_MEMORY, T.WRITE_MEMORY}
    ),
    R.SOURCE_DISCOVERY: frozenset(
        {
            T.WEB_SEARCH,
            T.FETCH_PUBLIC_URL,
            T.PROBE_SOURCE_ENDPOINT,
            T.PROPOSE_SOURCE,
            T.READ_REGISTRY,
            T.READ_MEMORY,
            T.WRITE_MEMORY,
        }
    ),
    R.JOB_COLLECTION: frozenset({T.FETCH_SOURCE_JOBS, T.READ_REGISTRY, T.READ_STATUS}),
    R.JOB_INTELLIGENCE: frozenset({T.EXTRACT_JOB_FIELDS, T.EXTRACT_SKILLS}),
    R.VERIFICATION: frozenset(
        {T.VERIFY_EVIDENCE, T.CHECK_DUPLICATES, T.FETCH_PUBLIC_URL, T.PROBE_SOURCE_ENDPOINT, T.READ_REGISTRY}
    ),
    R.REPORTING: frozenset({T.READ_REGISTRY, T.READ_STATUS, T.ENQUEUE_PDF}),
    R.DELIVERY: frozenset({T.ENQUEUE_EMAIL, T.READ_DELIVERY_STATUS}),
}

PERMISSIONS = MappingProxyType(_MATRIX)

NETWORK_TOOLS = frozenset({T.WEB_SEARCH, T.FETCH_PUBLIC_URL, T.PROBE_SOURCE_ENDPOINT, T.FETCH_SOURCE_JOBS})
SIDE_EFFECT_TOOLS = frozenset(
    {
        T.PROPOSE_COMPANY,
        T.PROPOSE_SOURCE,
        T.WRITE_MEMORY,
        T.PAUSE_SOURCE,
        T.REQUEST_TARGETED_RETRY,
        T.REQUEST_APPROVAL,
        T.ENQUEUE_PDF,
        T.ENQUEUE_EMAIL,
    }
)
# Actions that always pause for a human even when the tool call itself is permitted.
APPROVAL_GATED = frozenset(
    {"enable_high_risk_source", "change_recipient", "change_policy", "browser_automation_source"}
)


class PermissionDeniedError(PermissionError):
    pass


def authorize(role: AgentRole, tool: str) -> ToolName:
    """Return the ToolName if `role` may call `tool`, else raise. Unknown tool names are denied."""
    try:
        tool_name = ToolName(tool)
    except ValueError as exc:
        raise PermissionDeniedError(f"unknown or privileged tool {tool!r} is not callable by agents") from exc
    if tool_name not in PERMISSIONS[role]:
        raise PermissionDeniedError(f"role {role.value!r} may not call {tool_name.value!r}")
    return tool_name

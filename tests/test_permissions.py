import pytest

from jobagent.domain.enums import AgentRole as R
from jobagent.domain.permissions import (
    NETWORK_TOOLS,
    PERMISSIONS,
    SIDE_EFFECT_TOOLS,
    PermissionDeniedError,
    PrivilegedAction,
    ToolName,
    authorize,
)

T = ToolName


def roles_with(tool):
    return {role for role, tools in PERMISSIONS.items() if tool in tools}


def test_every_role_has_an_entry():
    assert set(PERMISSIONS) == set(R)


def test_every_tool_is_assigned_to_at_least_one_role():
    assigned = set().union(*PERMISSIONS.values())
    assert assigned == set(ToolName)


def test_matrix_is_read_only():
    with pytest.raises(TypeError):
        PERMISSIONS[R.DELIVERY] = frozenset(ToolName)  # type: ignore[index]


def test_untrusted_content_reader_has_no_network_or_side_effects():
    allowed = PERMISSIONS[R.JOB_INTELLIGENCE]
    assert allowed == {T.EXTRACT_JOB_FIELDS, T.EXTRACT_SKILLS}
    assert not allowed & (NETWORK_TOOLS | SIDE_EFFECT_TOOLS)


def test_no_role_mixes_extraction_with_network_or_side_effects():
    extraction = {T.EXTRACT_JOB_FIELDS, T.EXTRACT_SKILLS}
    for role, tools in PERMISSIONS.items():
        if tools & extraction:
            assert not tools & (NETWORK_TOOLS | SIDE_EFFECT_TOOLS), role


def test_only_delivery_can_enqueue_email_and_only_reporting_pdfs():
    assert roles_with(T.ENQUEUE_EMAIL) == {R.DELIVERY}
    assert roles_with(T.ENQUEUE_PDF) == {R.REPORTING}


def test_only_supervisor_can_pause_sources_or_request_approval():
    assert roles_with(T.PAUSE_SOURCE) == {R.SUPERVISOR}
    assert roles_with(T.REQUEST_APPROVAL) == {R.SUPERVISOR}
    assert R.SUPERVISOR not in roles_with(T.PROPOSE_SOURCE)


def test_job_collection_cannot_search_the_web_or_propose():
    tools = PERMISSIONS[R.JOB_COLLECTION]
    assert T.WEB_SEARCH not in tools and T.PROPOSE_COMPANY not in tools and T.PROPOSE_SOURCE not in tools


@pytest.mark.parametrize("role", list(R))
@pytest.mark.parametrize("action", list(PrivilegedAction))
def test_privileged_actions_are_not_callable_by_any_role(role, action):
    with pytest.raises(PermissionDeniedError):
        authorize(role, action.value)


def test_privileged_names_do_not_collide_with_tool_names():
    assert {a.value for a in PrivilegedAction}.isdisjoint({t.value for t in ToolName})


def test_authorize_default_deny_and_allow():
    assert authorize(R.COMPANY_DISCOVERY, "web_search") is T.WEB_SEARCH
    with pytest.raises(PermissionDeniedError):
        authorize(R.JOB_INTELLIGENCE, "web_search")
    with pytest.raises(PermissionDeniedError):
        authorize(R.DELIVERY, "no_such_tool")

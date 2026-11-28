"""Compatibility smoke test: LangGraph + PostgresSaver (psycopg 3) can persist and resume state.

This proves the pinned versions work together and that a *new* connection (i.e. a restarted worker)
sees the saved state. It does not test any job-agent graph; those arrive in later stages.
"""

from __future__ import annotations

import os
from typing import TypedDict
from uuid import uuid4

import pytest

pytestmark = pytest.mark.db


class State(TypedDict):
    n: int


def _build(checkpointer):
    from langgraph.graph import END, START, StateGraph

    def increment(state: State) -> State:
        return {"n": state["n"] + 1}

    g = StateGraph(State)
    g.add_node("increment", increment)
    g.add_edge(START, "increment")
    g.add_edge("increment", END)
    return g.compile(checkpointer=checkpointer)


def test_state_survives_a_new_connection(migrated_url):
    from langgraph.checkpoint.postgres import PostgresSaver

    assert os.environ.get("LANGGRAPH_STRICT_MSGPACK") == "true"
    config = {"configurable": {"thread_id": f"stage1-smoke-{uuid4()}"}}  # keep thread ids < 255 chars

    with PostgresSaver.from_conn_string(migrated_url) as saver:
        saver.setup()  # creates LangGraph's own tables once
        assert _build(saver).invoke({"n": 1}, config) == {"n": 2}

    with PostgresSaver.from_conn_string(migrated_url) as restarted:  # "worker restart"
        graph = _build(restarted)
        snapshot = graph.get_state(config)
        assert snapshot.values == {"n": 2}
        assert len(list(graph.get_state_history(config))) >= 2

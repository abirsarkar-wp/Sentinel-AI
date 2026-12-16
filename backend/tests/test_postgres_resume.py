"""Approval survives a backend restart. Runs only when TEST_POSTGRES_URL points at a disposable database."""

import os

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

URL = os.getenv("TEST_POSTGRES_URL")
pytestmark = pytest.mark.skipif(not URL, reason="set TEST_POSTGRES_URL to run")


def _runner(sf, pool):
    from langgraph.checkpoint.postgres import PostgresSaver

    from app.agent.graph import build_graph
    from app.agent.service import Runner
    from app.llm.providers import FakeLLM

    saver = PostgresSaver(pool)
    saver.setup()
    return Runner(sf, build_graph(sf, FakeLLM(), saver), "fake")


def test_approval_resumes_after_restart():
    from psycopg_pool import ConnectionPool

    from app.core.auth import User
    from app.database.models import Base, Ticket
    from app.database.session import make_engine

    engine = make_engine(URL)
    Base.metadata.create_all(engine)
    sf = sessionmaker(bind=engine, expire_on_commit=False)
    kw = {"autocommit": True, "prepare_threshold": 0}
    with sf() as s:
        before = s.scalar(select(func.count()).select_from(Ticket))
    with ConnectionPool(URL, kwargs=kw) as pool:
        v = _runner(sf, pool).start(User("alice", "user"), "Create a ticket about restart test")
    assert v["status"] == "awaiting_approval"
    with ConnectionPool(URL, kwargs=kw) as pool:  # a fresh process: new pool, new graph, same database
        v = _runner(sf, pool).decide(User("rita", "reviewer"), v["approvals"][0]["approval_id"], True)
    with sf() as s:
        assert v["status"] == "completed" and s.scalar(select(func.count()).select_from(Ticket)) == before + 1

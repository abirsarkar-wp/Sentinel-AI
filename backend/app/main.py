from contextlib import ExitStack, asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from langgraph.checkpoint.memory import InMemorySaver

from app.agent.graph import build_graph
from app.agent.service import Runner
from app.api.routes import router
from app.core.config import settings
from app.database.session import SessionLocal
from app.llm.providers import get_llm, preflight


def _checkpointer(stack: ExitStack):
    if settings.database_url.startswith("postgres"):
        from langgraph.checkpoint.postgres import PostgresSaver
        from psycopg_pool import ConnectionPool

        pool = stack.enter_context(
            ConnectionPool(
                settings.database_url.replace("postgresql+psycopg://", "postgresql://"),
                kwargs={"autocommit": True, "prepare_threshold": 0},
            )
        )
        saver = PostgresSaver(pool)
        saver.setup()
        return saver
    # shortcut: in-memory checkpoints in SQLite dev mode; paused approvals are lost on restart. Use Postgres.
    return InMemorySaver()


@asynccontextmanager
async def lifespan(app: FastAPI):
    with ExitStack() as stack:
        preflight(settings.llm_provider, settings.llm_model, settings.llm_api_key, settings.llm_base_url)
        if settings.fallback_provider:
            preflight(settings.fallback_provider, settings.fallback_model, settings.fallback_api_key)
        graph = build_graph(SessionLocal, get_llm(), _checkpointer(stack))
        app.state.runner = Runner(SessionLocal, graph, settings.llm_provider)
        yield


app = FastAPI(title="SentinelAI", version="1.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_methods=["GET", "POST"],
    allow_headers=["X-API-Key", "Content-Type"],
)
app.include_router(router)

import os

os.environ["DATABASE_URL"] = "sqlite://"
os.environ["LLM_PROVIDER"] = "fake"
os.environ["RATE_LIMIT_PER_MIN"] = "10000"
os.environ["LLM_RETRIES"] = "0"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.database.models import Base  # noqa: E402
from app.database.session import engine  # noqa: E402

ALICE = {"X-API-Key": "alice-demo-key"}
BOB = {"X-API-Key": "bob-demo-key"}
RITA = {"X-API-Key": "rita-demo-key"}


@pytest.fixture()
def client():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    from app.main import app

    with TestClient(app) as c:
        yield c


@pytest.fixture()
def runner(client):
    return client.app.state.runner

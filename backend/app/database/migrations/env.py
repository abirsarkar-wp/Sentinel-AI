from alembic import context

from app.core.config import settings
from app.database.models import Base
from app.database.session import make_engine

with make_engine(settings.database_url).connect() as conn:
    context.configure(connection=conn, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()

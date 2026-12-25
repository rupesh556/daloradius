from alembic import context

from app import models  # noqa: F401
from app.db import Base, engine

if context.is_offline_mode():
    raise SystemExit("Run migrations against a live database")
with engine().connect() as c:
    context.configure(connection=c, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()

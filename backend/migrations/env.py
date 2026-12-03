from alembic import context

from app.core.config import get_settings
from app.db import models
from app.db.session import get_engine

config = context.config
metadata = models.Base.metadata


def run_on_connection(connection):
    context.configure(connection=connection, target_metadata=metadata, compare_type=True, compare_server_default=True)
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    context.configure(url=get_settings().database_url, target_metadata=metadata, literal_binds=True,
                      dialect_opts={"paramstyle": "named"})
    with context.begin_transaction():
        context.run_migrations()
elif config.attributes.get("connection") is not None:
    run_on_connection(config.attributes["connection"])
else:
    with get_engine().connect() as connection:
        run_on_connection(connection)

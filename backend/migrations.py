"""Small compatibility migrations for databases created before user accounts."""

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError


ADDITIONAL_COLUMNS = {
    "restaurants": {
        "user_id": "INTEGER",
    },
    "photos": {
        "user_id": "INTEGER",
        "storage_url": "VARCHAR(2000)",
        "storage_key": "VARCHAR(1000)",
    },
}


def apply_compatibility_migrations(engine: Engine) -> None:
    inspector = inspect(engine)
    table_names = set(inspector.get_table_names())
    with engine.begin() as connection:
        for table_name, columns in ADDITIONAL_COLUMNS.items():
            if table_name not in table_names:
                continue
            existing = {column["name"] for column in inspector.get_columns(table_name)}
            for column_name, sql_type in columns.items():
                if column_name in existing:
                    continue
                try:
                    connection.execute(
                        text(f"ALTER TABLE {table_name} ADD COLUMN {column_name} {sql_type}")
                    )
                except DBAPIError as exc:
                    # Another serverless cold start may have added it concurrently.
                    if "already exists" not in str(exc).lower() and "duplicate" not in str(exc).lower():
                        raise

        for statement in (
            "CREATE INDEX IF NOT EXISTS ix_restaurants_user_id ON restaurants (user_id)",
            "CREATE INDEX IF NOT EXISTS ix_photos_user_id ON photos (user_id)",
        ):
            connection.execute(text(statement))

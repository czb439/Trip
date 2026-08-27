"""Database configuration for local SQLite and cloud PostgreSQL."""

import os
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.orm import declarative_base, sessionmaker


BASE_DIR = Path(__file__).resolve().parent.parent
RAW_DATABASE_URL = os.getenv("DATABASE_URL", "").strip()

if os.getenv("VERCEL") and not RAW_DATABASE_URL:
    raise RuntimeError("DATABASE_URL is required on Vercel. Connect a Neon database first.")


def _sqlalchemy_url(raw_url: str) -> str:
    """Use psycopg 3 when Vercel/Neon supplies a generic Postgres URL."""
    if raw_url.startswith("postgres://"):
        return "postgresql+psycopg://" + raw_url[len("postgres://") :]
    if raw_url.startswith("postgresql://"):
        return "postgresql+psycopg://" + raw_url[len("postgresql://") :]
    return raw_url


if RAW_DATABASE_URL:
    DATABASE_URL = _sqlalchemy_url(RAW_DATABASE_URL)
    DB_PATH = None
    engine = create_engine(
        DATABASE_URL,
        pool_pre_ping=True,
        pool_recycle=300,
    )
else:
    DB_PATH = Path(
        os.getenv("TRAVEL_TRACKER_DB_PATH", BASE_DIR / "data" / "travel.db")
    ).resolve()
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    DATABASE_URL = f"sqlite:///{DB_PATH.as_posix()}"
    engine = create_engine(
        DATABASE_URL,
        connect_args={"check_same_thread": False},
    )


if engine.dialect.name == "sqlite":

    @event.listens_for(engine, "connect")
    def configure_sqlite(connection, _connection_record):
        """Keep SQLite reliable under concurrent browser requests."""
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.close()


SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    expire_on_commit=False,
    bind=engine,
)
Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def database_backend() -> str:
    return "postgresql" if RAW_DATABASE_URL else "sqlite"

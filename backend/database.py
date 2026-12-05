"""SQLAlchemy database engine and session management (SQLite local / PostgreSQL Supabase)."""

from typing import Generator
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from backend.config import settings

db_url = settings.normalized_database_url
is_sqlite = db_url.startswith("sqlite")

connect_args = {"check_same_thread": False} if is_sqlite else {}
engine_kwargs = {"connect_args": connect_args, "pool_pre_ping": True}
if not is_sqlite:
    engine_kwargs["pool_size"] = 3
    engine_kwargs["max_overflow"] = 5

engine = create_engine(db_url, **engine_kwargs)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class Base(DeclarativeBase):
    pass


def _ensure_company_columns() -> None:
    inspector = inspect(engine)
    if "companies" not in inspector.get_table_names():
        return
    existing = {col["name"] for col in inspector.get_columns("companies")}
    migrations = [
        ("cmf_market", "VARCHAR(4) NOT NULL DEFAULT 'V'"),
        ("cmf_entity_type", "VARCHAR(16) NOT NULL DEFAULT 'RVEMI'"),
        ("index_group", "VARCHAR(16) NOT NULL DEFAULT 'IGPA'"),
        ("is_watchlist", "BOOLEAN NOT NULL DEFAULT 0"),
    ]
    with engine.begin() as conn:
        for col_name, col_def in migrations:
            if col_name not in existing:
                conn.execute(text(f"ALTER TABLE companies ADD COLUMN {col_name} {col_def}"))


def init_db() -> None:
    """Create all tables (including Portfolio, Calendar, Rules, Transactions) and apply migrations."""
    from backend import models  # noqa: F401

    Base.metadata.create_all(bind=engine)
    _ensure_company_columns()


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

import os

from dotenv import load_dotenv
from sqlmodel import Session, create_engine

load_dotenv()


def _normalize_db_url(url: str) -> str:
    if url.startswith("postgresql://"):
        return url.replace("postgresql://", "postgresql+psycopg://", 1)
    return url


DATABASE_URL = _normalize_db_url(
    os.getenv("DATABASE_URL", "postgresql+psycopg://shipsense:shipsense@localhost:5432/shipsense")
)

engine = create_engine(
    DATABASE_URL,
    pool_size=int(os.getenv("DB_POOL_SIZE", "10")),
    max_overflow=int(os.getenv("DB_MAX_OVERFLOW", "20")),
    pool_timeout=int(os.getenv("DB_POOL_TIMEOUT", "30")),
    pool_recycle=int(os.getenv("DB_POOL_RECYCLE", "1800")),
    connect_args={"connect_timeout": int(os.getenv("DB_CONNECT_TIMEOUT", "5"))},
)


def create_db_and_tables() -> None:
    """Deprecated: schema changes must be applied with Alembic."""
    raise RuntimeError("Run `alembic upgrade head` to create or update the database schema")


def get_session():
    with Session(engine) as session:
        yield session

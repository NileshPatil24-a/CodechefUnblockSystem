from collections.abc import Generator
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings


settings = get_settings()

connect_args = {}
if settings.database_url.startswith("sqlite"):
    connect_args = {"check_same_thread": False}

engine = create_engine(
    settings.database_url,
    connect_args=connect_args,
    pool_pre_ping=True,
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class Base(DeclarativeBase):
    pass


def get_db() -> Generator[Session, None, None]:
    """Yield a database session per request."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    """Create active tables and remove any legacy unblocked-user / unused tables."""
    from sqlalchemy import inspect, text
    from app import models  # noqa: F401

    Base.metadata.create_all(bind=engine)
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    if "users" in tables:
        user_cols = {col["name"] for col in inspector.get_columns("users")}
        with engine.begin() as conn:
            if "codechef_username" not in user_cols:
                conn.execute(
                    text("ALTER TABLE users ADD COLUMN codechef_username VARCHAR(120) NOT NULL DEFAULT ''")
                )
            if "codechef_password_enc" not in user_cols:
                conn.execute(
                    text("ALTER TABLE users ADD COLUMN codechef_password_enc TEXT NOT NULL DEFAULT ''")
                )
            if "codechef_connected" not in user_cols:
                conn.execute(
                    text("ALTER TABLE users ADD COLUMN codechef_connected BOOLEAN NOT NULL DEFAULT 0")
                )
            if "codechef_chrome_profile" not in user_cols:
                conn.execute(
                    text("ALTER TABLE users ADD COLUMN codechef_chrome_profile VARCHAR(255) NOT NULL DEFAULT ''")
                )

    # Drop legacy tables that stored unblocked student records or unused demo data
    legacy_tables = (
        "unblock_requests",
        "audit_logs",
        "auto_unblock_activities",
        "whatsapp_groups",
        "assessments",
        "colleges",
        "support_operators",
    )
    existing_legacy = [t for t in legacy_tables if t in tables]
    if existing_legacy:
        with engine.begin() as conn:
            for tbl in existing_legacy:
                conn.execute(text(f'DROP TABLE IF EXISTS "{tbl}"'))

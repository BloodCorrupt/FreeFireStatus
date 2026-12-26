import os
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import declarative_base, sessionmaker
from app.config import settings

db_url = settings.database_url
connect_args = {}

if db_url.startswith("sqlite"):
    connect_args = {"check_same_thread": False}
    # Ensure directory exists for file-based sqlite DBs like sqlite:///./data/ff_status.db
    if db_url.startswith("sqlite:///") and not db_url.startswith("sqlite:///:memory:"):
        db_path = db_url.replace("sqlite:///", "", 1)
        parent = os.path.dirname(db_path)
        if parent:
            os.makedirs(parent, exist_ok=True)

engine_kwargs = {
    "connect_args": connect_args,
    "pool_pre_ping": True,
}
if not db_url.startswith("sqlite"):
    engine_kwargs["pool_recycle"] = 300

engine = create_engine(db_url, **engine_kwargs)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_db_dialect() -> str:
    return engine.dialect.name


def ensure_schema_columns() -> None:
    """Safely add new columns to existing guest_accounts table across SQLite/Postgres/MySQL."""
    inspector = inspect(engine)
    if "guest_accounts" not in inspector.get_table_names():
        return
    existing = {col["name"] for col in inspector.get_columns("guest_accounts")}
    dialect = engine.dialect.name
    ts_type = "TIMESTAMP" if dialect == "postgresql" else "DATETIME"
    additions = {
        "session_token": "TEXT",
        "session_url": "VARCHAR(255)",
        "session_key_b64": "VARCHAR(64)",
        "session_iv_b64": "VARCHAR(64)",
        "session_timestamp": "INTEGER",
        "online_ip_port": "VARCHAR(120)",
        "session_expires_at": ts_type,
    }
    with engine.begin() as conn:
        for col_name, col_type in additions.items():
            if col_name not in existing:
                conn.execute(text(f"ALTER TABLE guest_accounts ADD COLUMN {col_name} {col_type}"))

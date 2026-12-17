from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from .config import settings


class Base(DeclarativeBase):
    pass


connect_args = {"check_same_thread": False} if settings.database_url.startswith("sqlite") else {}
engine = create_engine(settings.database_url, connect_args=connect_args, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def ensure_compat_schema() -> None:
    """Apply small additive upgrades for existing local SQLite/Postgres DBs."""
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    upgrades = {
        "orders": {"source": "VARCHAR(24) DEFAULT 'demo'"},
        "refunds": {"source": "VARCHAR(24) DEFAULT 'demo'"},
        "settlements": {"utr": "VARCHAR(96)", "source": "VARCHAR(24) DEFAULT 'demo'"},
        "expenses": {"source": "VARCHAR(24) DEFAULT 'demo'"},
    }
    for table, columns_to_add in upgrades.items():
        if table not in tables:
            continue
        existing = {column["name"] for column in inspector.get_columns(table)}
        for column, sql_type in columns_to_add.items():
            if column not in existing:
                with engine.begin() as connection:
                    connection.exec_driver_sql(f"ALTER TABLE {table} ADD COLUMN {column} {sql_type}")

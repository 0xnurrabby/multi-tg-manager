from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase
from .config import settings


class Base(DeclarativeBase):
    pass


_is_sqlite = settings.DB_URL.startswith("sqlite")
# For SQLite, give writers a busy timeout so concurrent startup writes (many
# accounts connecting at once) wait for the file lock instead of raising
# "database is locked".
_connect_args = {"timeout": 30} if _is_sqlite else {}

engine = create_async_engine(
    settings.DB_URL,
    echo=False,
    future=True,
    connect_args=_connect_args,
    pool_size=50,
    max_overflow=100,
    pool_timeout=60,
)
AsyncSessionLocal = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)

if _is_sqlite:
    @event.listens_for(engine.sync_engine, "connect")
    def _set_sqlite_pragmas(dbapi_conn, _record):
        # WAL lets readers and a writer coexist; busy_timeout backs up the
        # connect_args timeout; NORMAL sync is the standard WAL pairing.
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA busy_timeout=30000")
        cur.execute("PRAGMA synchronous=NORMAL")
        cur.close()


async def init_db():
    from . import models  # noqa: F401
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        if _is_sqlite:
            await _migrate_sqlite(conn)


async def _migrate_sqlite(conn):
    """Lightweight column migrations for existing SQLite databases.

    `create_all` never alters an existing table, so new model columns must be
    added explicitly here. Safe to run on every start (idempotent).
    """
    res = await conn.exec_driver_sql("PRAGMA table_info('security_messages')")
    cols = {row[1] for row in res.all()}
    if "buttons_json" not in cols:
        await conn.exec_driver_sql(
            "ALTER TABLE security_messages ADD COLUMN buttons_json TEXT DEFAULT '[]'"
        )
    if "action_status" not in cols:
        await conn.exec_driver_sql(
            "ALTER TABLE security_messages ADD COLUMN action_status VARCHAR(32) DEFAULT ''"
        )

    res = await conn.exec_driver_sql("PRAGMA table_info('accounts')")
    account_cols = {row[1] for row in res.all()}
    if "login_email_address" not in account_cols:
        await conn.exec_driver_sql(
            "ALTER TABLE accounts ADD COLUMN login_email_address VARCHAR(255) DEFAULT ''"
        )
    if "recovery_email" not in account_cols:
        await conn.exec_driver_sql(
            "ALTER TABLE accounts ADD COLUMN recovery_email VARCHAR(255) DEFAULT ''"
        )
    if "tg_since" not in account_cols:
        await conn.exec_driver_sql("ALTER TABLE accounts ADD COLUMN tg_since DATETIME")

    res = await conn.exec_driver_sql("PRAGMA table_info('ai_chat_messages')")
    ai_cols = {row[1] for row in res.all()}
    if "reply_to_text" not in ai_cols:
        await conn.exec_driver_sql(
            "ALTER TABLE ai_chat_messages ADD COLUMN reply_to_text TEXT"
        )
    if "reaction" not in ai_cols:
        await conn.exec_driver_sql(
            "ALTER TABLE ai_chat_messages ADD COLUMN reaction VARCHAR(8)"
        )
    if "is_custom" not in ai_cols:
        await conn.exec_driver_sql(
            "ALTER TABLE ai_chat_messages ADD COLUMN is_custom BOOLEAN DEFAULT 0"
        )

    res = await conn.exec_driver_sql("PRAGMA table_info('accounts')")
    account_cols = {row[1] for row in res.all()}
    if "login_email_pattern" not in account_cols:
        await conn.exec_driver_sql(
            "ALTER TABLE accounts ADD COLUMN login_email_pattern VARCHAR(255) DEFAULT ''"
        )
    if "email_checked_at" not in account_cols:
        await conn.exec_driver_sql(
            "ALTER TABLE accounts ADD COLUMN email_checked_at DATETIME"
        )
    if "stars_balance" not in account_cols:
        await conn.exec_driver_sql(
            "ALTER TABLE accounts ADD COLUMN stars_balance INTEGER DEFAULT 0"
        )
    if "stars_checked_at" not in account_cols:
        await conn.exec_driver_sql(
            "ALTER TABLE accounts ADD COLUMN stars_checked_at DATETIME"
        )
    if "gifts_count" not in account_cols:
        await conn.exec_driver_sql(
            "ALTER TABLE accounts ADD COLUMN gifts_count INTEGER DEFAULT 0"
        )
    if "gifts_stars" not in account_cols:
        await conn.exec_driver_sql(
            "ALTER TABLE accounts ADD COLUMN gifts_stars INTEGER DEFAULT 0"
        )
    if "gifts_convertible" not in account_cols:
        await conn.exec_driver_sql(
            "ALTER TABLE accounts ADD COLUMN gifts_convertible INTEGER DEFAULT 0"
        )
    if "gifts_checked_at" not in account_cols:
        await conn.exec_driver_sql(
            "ALTER TABLE accounts ADD COLUMN gifts_checked_at DATETIME"
        )
    if "sell_source" not in account_cols:
        await conn.exec_driver_sql(
            "ALTER TABLE accounts ADD COLUMN sell_source VARCHAR(16) DEFAULT ''"
        )
    if "tdata_done_at" not in account_cols:
        await conn.exec_driver_sql(
            "ALTER TABLE accounts ADD COLUMN tdata_done_at DATETIME"
        )

    res = await conn.exec_driver_sql("PRAGMA table_info('ai_chat_profiles')")
    prof_cols = {row[1] for row in res.all()}
    if "reset_at" not in prof_cols:
        await conn.exec_driver_sql(
            "ALTER TABLE ai_chat_profiles ADD COLUMN reset_at DATETIME"
        )
    if "limit_day" not in prof_cols:
        await conn.exec_driver_sql(
            "ALTER TABLE ai_chat_profiles ADD COLUMN limit_day VARCHAR(10)"
        )
    if "daily_limit" not in prof_cols:
        await conn.exec_driver_sql(
            "ALTER TABLE ai_chat_profiles ADD COLUMN daily_limit INTEGER DEFAULT 100"
        )

    await conn.exec_driver_sql(
        "CREATE INDEX IF NOT EXISTS ix_ai_chat_messages_direction_created "
        "ON ai_chat_messages (direction, created_at)"
    )
    await conn.exec_driver_sql(
        "CREATE INDEX IF NOT EXISTS ix_ai_chat_messages_account_created "
        "ON ai_chat_messages (account_id, created_at)"
    )

    # New report tables are created by create_all; this only handles a DB that
    # already has the table from a previous build.
    res = await conn.exec_driver_sql("PRAGMA table_info('report_campaigns')")
    report_cols = {row[1] for row in res.all()}
    if report_cols and "dry_run" not in report_cols:
        await conn.exec_driver_sql(
            "ALTER TABLE report_campaigns ADD COLUMN dry_run BOOLEAN DEFAULT 0"
        )


async def get_db():
    async with AsyncSessionLocal() as session:
        yield session

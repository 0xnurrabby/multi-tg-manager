import json
from datetime import datetime
from sqlalchemy import String, Integer, DateTime, Boolean, Text, ForeignKey, Float
from sqlalchemy.orm import Mapped, mapped_column, relationship
from .db import Base


class Account(Base):
    __tablename__ = "accounts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    phone: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    tg_user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    first_name: Mapped[str] = mapped_column(String(64), default="")
    last_name: Mapped[str] = mapped_column(String(64), default="")
    username: Mapped[str] = mapped_column(String(64), default="")
    bio: Mapped[str] = mapped_column(String(140), default="")
    session_file: Mapped[str] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(16), default="disconnected")  # connected/disconnected/banned
    has_2fa: Mapped[bool] = mapped_column(Boolean, default=False)
    login_email_pattern: Mapped[str] = mapped_column(String(255), default="")
    # Full address when we know it (set through this app); Telegram only returns
    # the masked pattern.
    login_email_address: Mapped[str] = mapped_column(String(255), default="")
    # Recovery email we set (or last saw) — Telegram never returns the confirmed one.
    recovery_email: Mapped[str] = mapped_column(String(255), default="")
    # Oldest Telegram (777000) service message date, used as the account-age guess.
    tg_since: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    email_checked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Telegram Stars balance, refreshed from payments.GetStarsStatus.
    stars_balance: Mapped[int] = mapped_column(Integer, default=0)
    stars_checked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Star gifts held by the account and what they are worth in stars.
    gifts_count: Mapped[int] = mapped_column(Integer, default=0)
    gifts_stars: Mapped[int] = mapped_column(Integer, default=0)
    # Only gifts younger than Telegram's 7-day window can still be converted.
    gifts_convertible: Mapped[int] = mapped_column(Integer, default=0)
    gifts_checked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Where 2FA was switched off from: "security" (For Sell) or "tdata" (Tdata
    # export). Keeps the two sell flows apart.
    sell_source: Mapped[str] = mapped_column(String(16), default="")
    # Set once a tdata folder was built for this account in the Tdata tab.
    tdata_done_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    is_online: Mapped[bool] = mapped_column(Boolean, default=False)
    last_seen: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    messages: Mapped[list["SecurityMessage"]] = relationship(back_populates="account", cascade="all,delete-orphan")


class SecurityMessage(Base):
    __tablename__ = "security_messages"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"))
    tg_msg_id: Mapped[int] = mapped_column(Integer)
    message_text: Mapped[str] = mapped_column(Text)
    type: Mapped[str] = mapped_column(String(32), default="unknown")
    is_read: Mapped[bool] = mapped_column(Boolean, default=False)
    received_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    # Inline buttons attached to this service message (login approval prompts
    # have Confirm/Decline callback buttons). Stored as a JSON list.
    buttons_json: Mapped[str] = mapped_column(Text, default="[]")
    action_status: Mapped[str] = mapped_column(String(32), default="")

    account: Mapped["Account"] = relationship(back_populates="messages")

    @property
    def buttons(self) -> list[dict]:
        try:
            data = json.loads(self.buttons_json or "[]")
            return data if isinstance(data, list) else []
        except Exception:
            return []


class GoneAccount(Base):
    """Tombstone for an account that left the active list — either banned by
    Telegram or manually removed. `account_id` is a plain int (NOT a FK) so the
    record survives the hard delete of the Account row. `old_serial` is the
    1-based position the account held among active (non-banned) accounts at the
    moment it left."""
    __tablename__ = "gone_accounts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tg_user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    phone: Mapped[str] = mapped_column(String(32), index=True)
    first_name: Mapped[str] = mapped_column(String(64), default="")
    last_name: Mapped[str] = mapped_column(String(64), default="")
    username: Mapped[str] = mapped_column(String(64), default="")
    old_serial: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reason: Mapped[str] = mapped_column(String(16), default="removed")  # banned/removed
    gone_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class AppSetting(Base):
    __tablename__ = "app_settings"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text)


class AiChatMessage(Base):
    """One line of an AI-driven conversation with the target Telegram bot.

    direction: "bot" for messages received from the bot, "me" for messages sent
    by the account. tg_msg_id is Telegram's message id (kept so a restart does
    not duplicate the same line when history is re-seeded).
    """
    __tablename__ = "ai_chat_messages"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), index=True)
    direction: Mapped[str] = mapped_column(String(8))
    text: Mapped[str] = mapped_column(Text)
    tg_msg_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reply_to_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    reaction: Mapped[str | None] = mapped_column(String(8), nullable=True)
    is_custom: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class AiChatProfile(Base):
    """Stable persona and long-lived context for one account's AI chat."""
    __tablename__ = "ai_chat_profiles"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), unique=True, index=True)
    persona: Mapped[str] = mapped_column(String(32))
    style: Mapped[str] = mapped_column(Text)
    language: Mapped[str] = mapped_column(String(16), default="English")
    topic: Mapped[str] = mapped_column(String(64), default="")
    # Messages before this moment are ignored for this account. Used when the
    # bot's character changes (for example, the new Meow cat persona) so old
    # service-style conversations do not leak into the fresh chat.
    reset_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    # Bangladesh calendar day when the bot stopped replying. Fill 100 skips
    # this account until the next daily reset.
    limit_day: Mapped[str | None] = mapped_column(String(10), nullable=True)
    # Real per-account daily cap enforced by the target bot (50 or 100).
    daily_limit: Mapped[int] = mapped_column(Integer, default=100)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PendingLogin(Base):
    """Temporary phone_code_hash storage between send_code and sign_in."""
    __tablename__ = "pending_logins"
    phone: Mapped[str] = mapped_column(String(32), primary_key=True)
    phone_code_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ReportCampaign(Base):
    """One mass-report batch. Kept forever so a target can be de-duplicated."""
    __tablename__ = "report_campaigns"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    target: Mapped[str] = mapped_column(String(255))
    # Normalised target (username / channel id / invite hash + message id). Used
    # to stop the same account reporting the same target twice.
    target_key: Mapped[str] = mapped_column(String(255), index=True)
    target_kind: Mapped[str] = mapped_column(String(16), default="peer")
    reason: Mapped[str] = mapped_column(String(24), default="spam")
    message: Mapped[str] = mapped_column(Text, default="")
    note: Mapped[str] = mapped_column(Text, default="")
    account_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    proxy_count: Mapped[int] = mapped_column(Integer, default=0)
    concurrency: Mapped[int] = mapped_column(Integer, default=2)
    delay_min: Mapped[float] = mapped_column(Float, default=15)
    delay_max: Mapped[float] = mapped_column(Float, default=45)
    status: Mapped[str] = mapped_column(String(16), default="running")
    dry_run: Mapped[bool] = mapped_column(Boolean, default=False)
    total: Mapped[int] = mapped_column(Integer, default=0)
    completed: Mapped[int] = mapped_column(Integer, default=0)
    success: Mapped[int] = mapped_column(Integer, default=0)
    failed: Mapped[int] = mapped_column(Integer, default=0)
    skipped: Mapped[int] = mapped_column(Integer, default=0)
    cooling: Mapped[int] = mapped_column(Integer, default=0)
    breaker: Mapped[bool] = mapped_column(Boolean, default=False)
    error: Mapped[str] = mapped_column(Text, default="")
    started_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class ReportLog(Base):
    """Per-account result of a report campaign (audit trail + duplicate guard)."""
    __tablename__ = "report_logs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    campaign_id: Mapped[int] = mapped_column(
        ForeignKey("report_campaigns.id", ondelete="CASCADE"), index=True
    )
    run_id: Mapped[str] = mapped_column(String(32), index=True)
    account_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    phone: Mapped[str] = mapped_column(String(32), default="")
    name: Mapped[str] = mapped_column(String(128), default="")
    proxy: Mapped[str] = mapped_column(String(255), default="")
    proxy_ip: Mapped[str] = mapped_column(String(64), default="")
    target: Mapped[str] = mapped_column(String(255), default="")
    reason: Mapped[str] = mapped_column(String(24), default="")
    status: Mapped[str] = mapped_column(String(16), default="")
    detail: Mapped[str] = mapped_column(Text, default="")
    response: Mapped[str] = mapped_column(Text, default="")
    message_text: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ReportCooldown(Base):
    """24-hour circuit breaker per account after FloodWait / PeerFlood."""
    __tablename__ = "report_cooldowns"
    account_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    until: Mapped[datetime] = mapped_column(DateTime, index=True)
    reason: Mapped[str] = mapped_column(String(32), default="flood")
    target: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

import enum
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    MetaData,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from .db import now


class Base(DeclarativeBase):
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(column_0_label)s",
            "uq": "uq_%(table_name)s_%(column_0_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s",
            "pk": "pk_%(table_name)s",
        }
    )
    type_annotation_map = {  # noqa: RUF012
        datetime: DateTime(timezone=True),
        dict[str, Any]: JSONB,
    }


def pk() -> Mapped[uuid.UUID]:
    return mapped_column(primary_key=True, default=uuid.uuid4)


class JobState(enum.StrEnum):
    awaiting_upload = "awaiting_upload"
    processing = "processing"
    queued = "queued"
    claimed = "claimed"
    printing = "printing"
    completed = "completed"
    rejected = "rejected"
    cancelled = "cancelled"
    expired = "expired"
    failed = "failed"
    needs_attention = "needs_attention"


ACTIVE_STATES = (
    JobState.awaiting_upload,
    JobState.processing,
    JobState.queued,
    JobState.claimed,
    JobState.printing,
)


class Role(enum.StrEnum):
    print = "print"  # may print
    manage = "manage"  # may also rename, switch on or off, set limits and print test pages


def one_of(column: str, values: type[enum.StrEnum]) -> CheckConstraint:
    allowed = ", ".join(f"'{v.value}'" for v in values)
    return CheckConstraint(f"{column} IN ({allowed})", name=column)


class User(Base):
    __tablename__ = "users"
    id: Mapped[uuid.UUID] = pk()
    email: Mapped[str] = mapped_column(String(320), unique=True)  # always lower case
    name: Mapped[str] = mapped_column(String(100))
    password_hash: Mapped[str]
    email_verified_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(default=now)


class WebSession(Base):
    __tablename__ = "sessions"
    id: Mapped[uuid.UUID] = pk()
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    user_agent: Mapped[str] = mapped_column(String(300), default="")
    ip: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(default=now)
    last_used_at: Mapped[datetime] = mapped_column(default=now)
    expires_at: Mapped[datetime]


class EmailToken(Base):
    """A one-time link sent by email, to verify an address or reset a password."""

    __tablename__ = "email_tokens"
    id: Mapped[uuid.UUID] = pk()
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    purpose: Mapped[str] = mapped_column(String(20))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime]


class Agent(Base):
    """One paired printer PC."""

    __tablename__ = "agents"
    id: Mapped[uuid.UUID] = pk()
    owner_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(100))
    version: Mapped[str] = mapped_column(String(40), default="")
    os: Mapped[str] = mapped_column(String(100), default="")
    secret_hash: Mapped[str | None] = mapped_column(String(64), unique=True)
    # Set the first time the PC uses its secret. Until then pairing can hand out a new one.
    secret_used_at: Mapped[datetime | None]
    last_seen_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(default=now)
    revoked_at: Mapped[datetime | None]


class Pairing(Base):
    __tablename__ = "pairings"
    id: Mapped[uuid.UUID] = pk()
    device_code_hash: Mapped[str] = mapped_column(String(64), unique=True)
    user_code: Mapped[str] = mapped_column(String(8), unique=True)
    machine_name: Mapped[str] = mapped_column(String(100))
    version: Mapped[str] = mapped_column(String(40), default="")
    os: Mapped[str] = mapped_column(String(100), default="")
    agent_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("agents.id", ondelete="CASCADE"))
    expires_at: Mapped[datetime]


class Printer(Base):
    __tablename__ = "printers"
    __table_args__ = (UniqueConstraint("agent_id", "local_name"),)
    id: Mapped[uuid.UUID] = pk()
    agent_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("agents.id", ondelete="CASCADE"))
    local_name: Mapped[str] = mapped_column(String(300))  # the name Windows knows it by
    display_name: Mapped[str] = mapped_column(String(100))
    capabilities: Mapped[dict[str, Any]]
    enabled: Mapped[bool] = mapped_column(default=False)  # the user put it online
    available: Mapped[bool] = mapped_column(default=True)  # still installed on the PC
    status: Mapped[str] = mapped_column(String(20), default="ready")
    status_message: Mapped[str] = mapped_column(String(300), default="")
    # Limits for people the printer is shared with. They do not apply to the owner.
    max_pages_per_job: Mapped[int | None]
    daily_page_limit: Mapped[int | None]
    created_at: Mapped[datetime] = mapped_column(default=now)

    agent: Mapped[Agent] = relationship(lazy="raise")


class PrinterAccess(Base):
    """A share. It is tied to an email, so it also works for someone who signs up later."""

    __tablename__ = "printer_access"
    __table_args__ = (UniqueConstraint("printer_id", "email"), one_of("role", Role))
    id: Mapped[uuid.UUID] = pk()
    printer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("printers.id", ondelete="CASCADE"))
    email: Mapped[str] = mapped_column(String(320), index=True)
    role: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(default=now)


class Document(Base):
    __tablename__ = "documents"
    id: Mapped[uuid.UUID] = pk()
    owner_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    filename: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(100))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    is_test_page: Mapped[bool] = mapped_column(default=False)
    page_count: Mapped[int | None]
    delete_by: Mapped[datetime]
    deleted_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(default=now)

    @property
    def upload_key(self) -> str:
        return f"uploads/{self.id}"

    @property
    def print_key(self) -> str:
        # The checked copy. An upload link cannot write here, so a file cannot be
        # swapped after it passed the checks.
        return f"print/{self.id}.pdf"


Index("ix_documents_to_delete", Document.delete_by, postgresql_where=Document.deleted_at.is_(None))


class PrintJob(Base):
    __tablename__ = "print_jobs"
    __table_args__ = (
        UniqueConstraint("user_id", "idempotency_key"),
        one_of("state", JobState),
        Index("ix_print_jobs_queue", "printer_id", "state", "created_at"),
        Index("ix_print_jobs_history", "user_id", "created_at"),
        Index(
            "ix_print_jobs_active",
            "state",
            postgresql_where="state IN (" + ", ".join(f"'{s.value}'" for s in ACTIVE_STATES) + ")",
        ),
    )
    id: Mapped[uuid.UUID] = pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    printer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("printers.id", ondelete="CASCADE"))
    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"), index=True
    )
    idempotency_key: Mapped[str] = mapped_column(String(100))
    request_hash: Mapped[str] = mapped_column(String(64))
    settings: Mapped[dict[str, Any]]
    state: Mapped[str] = mapped_column(String(20))
    message: Mapped[str] = mapped_column(String(300), default="")
    pages: Mapped[int | None]  # printed sides of paper, all copies together
    attempts: Mapped[int] = mapped_column(default=0)
    cancel_requested: Mapped[bool] = mapped_column(default=False)  # the PC has to stop it
    claim_token_hash: Mapped[str | None] = mapped_column(String(64))
    lease_expires_at: Mapped[datetime | None]
    expires_at: Mapped[datetime]
    created_at: Mapped[datetime] = mapped_column(default=now)
    updated_at: Mapped[datetime] = mapped_column(default=now, onupdate=now)
    finished_at: Mapped[datetime | None]

    document: Mapped[Document] = relationship(lazy="raise")
    printer: Mapped[Printer] = relationship(lazy="raise")


class JobEvent(Base):
    __tablename__ = "job_events"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    job_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("print_jobs.id", ondelete="CASCADE"), index=True
    )
    state: Mapped[str] = mapped_column(String(20))
    message: Mapped[str] = mapped_column(String(300), default="")
    created_at: Mapped[datetime] = mapped_column(default=now)

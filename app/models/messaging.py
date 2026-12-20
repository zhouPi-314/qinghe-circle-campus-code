"""私聊、已读、举报、拉黑与限速的持久化映射。"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import ForeignKey, ForeignKeyConstraint, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app import db


class PrivateConversation(db.Model):
    __tablename__ = "private_conversations"

    id: Mapped[int] = mapped_column(primary_key=True)
    university_id: Mapped[int] = mapped_column(ForeignKey("universities.id"))
    circulation_request_id: Mapped[int]
    participant_low_user_id: Mapped[int]
    participant_high_user_id: Mapped[int]
    created_at: Mapped[datetime] = mapped_column()

    __table_args__ = (
        ForeignKeyConstraint(
            ["circulation_request_id", "university_id"],
            ["circulation_requests.id", "circulation_requests.university_id"],
        ),
        ForeignKeyConstraint(
            ["participant_low_user_id", "university_id"], ["users.id", "users.university_id"]
        ),
        ForeignKeyConstraint(
            ["participant_high_user_id", "university_id"], ["users.id", "users.university_id"]
        ),
        UniqueConstraint(
            "circulation_request_id", name="private_conversations_circulation_request_id_key"
        ),
        UniqueConstraint("id", "university_id", name="private_conversations_id_university_id_key"),
    )


class PrivateMessage(db.Model):
    __tablename__ = "private_messages"

    id: Mapped[int] = mapped_column(primary_key=True)
    university_id: Mapped[int] = mapped_column(ForeignKey("universities.id"))
    conversation_id: Mapped[int]
    sender_user_id: Mapped[int]
    body: Mapped[str] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column()
    read_at: Mapped[datetime | None] = mapped_column()

    __table_args__ = (
        ForeignKeyConstraint(
            ["conversation_id", "university_id"],
            ["private_conversations.id", "private_conversations.university_id"],
        ),
        ForeignKeyConstraint(
            ["sender_user_id", "university_id"], ["users.id", "users.university_id"]
        ),
        UniqueConstraint("id", "university_id", name="private_messages_id_university_id_key"),
    )


class PrivateMessageReadCursor(db.Model):
    __tablename__ = "private_message_read_cursors"

    conversation_id: Mapped[int] = mapped_column(
        ForeignKey("private_conversations.id"), primary_key=True
    )
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    last_read_message_id: Mapped[int] = mapped_column(default=0)
    updated_at: Mapped[datetime] = mapped_column()


class UserMessageBlock(db.Model):
    __tablename__ = "user_message_blocks"

    id: Mapped[int] = mapped_column(primary_key=True)
    university_id: Mapped[int] = mapped_column(ForeignKey("universities.id"))
    blocker_user_id: Mapped[int]
    blocked_user_id: Mapped[int]
    created_at: Mapped[datetime] = mapped_column()

    __table_args__ = (
        ForeignKeyConstraint(
            ["blocker_user_id", "university_id"], ["users.id", "users.university_id"]
        ),
        ForeignKeyConstraint(
            ["blocked_user_id", "university_id"], ["users.id", "users.university_id"]
        ),
        UniqueConstraint(
            "blocker_user_id", "blocked_user_id", name="user_message_blocks_pair_key"
        ),
    )


class PrivateMessageReport(db.Model):
    __tablename__ = "private_message_reports"

    id: Mapped[int] = mapped_column(primary_key=True)
    university_id: Mapped[int] = mapped_column(ForeignKey("universities.id"))
    conversation_id: Mapped[int]
    message_id: Mapped[int]
    reporter_user_id: Mapped[int]
    reason: Mapped[str] = mapped_column(String(32))
    detail: Mapped[str | None] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(String(16), default="open")
    reviewed_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    reviewed_at: Mapped[datetime | None] = mapped_column()
    resolution_note: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column()

    __table_args__ = (
        ForeignKeyConstraint(
            ["conversation_id", "university_id"],
            ["private_conversations.id", "private_conversations.university_id"],
        ),
        ForeignKeyConstraint(
            ["message_id", "university_id"],
            ["private_messages.id", "private_messages.university_id"],
        ),
        ForeignKeyConstraint(
            ["reporter_user_id", "university_id"], ["users.id", "users.university_id"]
        ),
        UniqueConstraint(
            "reporter_user_id", "message_id", name="private_reports_reporter_message_key"
        ),
    )


class PrivateMessageRateLimit(db.Model):
    __tablename__ = "private_message_rate_limits"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    window_started_at: Mapped[datetime] = mapped_column()
    sent_count: Mapped[int] = mapped_column(default=0)
    updated_at: Mapped[datetime] = mapped_column()


__all__ = [
    "PrivateConversation",
    "PrivateMessage",
    "PrivateMessageRateLimit",
    "PrivateMessageReadCursor",
    "PrivateMessageReport",
    "UserMessageBlock",
]

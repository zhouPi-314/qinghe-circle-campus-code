"""已接受流转的双方私聊 MVP。

入口始终由流转申请推导对方，不接受客户端提交任意收件人。服务层同时限制
参与关系、已接受状态、双向拉黑、文本长度和发送频率。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app import db
from app.core.errors import (
    ConflictError,
    InputError,
    NotFoundError,
    PermissionDeniedError,
    TooManyRequestsError,
)
from app.models.circulation import CirculationRequest
from app.models.governance import StatusHistory
from app.models.messaging import (
    PrivateConversation,
    PrivateMessage,
    PrivateMessageRateLimit,
    PrivateMessageReadCursor,
    PrivateMessageReport,
    UserMessageBlock,
)
from app.models.user import User

MESSAGE_MAX_LENGTH = 500
MESSAGE_RATE_LIMIT = 20
MESSAGE_RATE_WINDOW = timedelta(minutes=1)
_ACCEPTED_STATUSES = (
    "accepted",
    "payment_pending",
    "handover_pending",
    "in_progress",
    "return_pending",
    "inspection_pending",
    "completed",
    "disputed",
)
REPORT_REASON_LABELS = {
    "harassment": "骚扰或辱骂",
    "fraud": "诈骗或诱导交易",
    "privacy": "泄露隐私",
    "spam": "广告或垃圾信息",
    "other": "其他",
}


@dataclass(frozen=True)
class Thread:
    request: CirculationRequest
    conversation: PrivateConversation | None
    counterpart: User
    messages: list[PrivateMessage]
    blocked_by_me: bool
    blocked_me: bool

    @property
    def can_send(self) -> bool:
        return not self.blocked_by_me and not self.blocked_me


def is_request_accepted(request: CirculationRequest) -> bool:
    """兼容旧数据：新申请写 accepted_at，旧申请查状态与历史。"""
    if request.accepted_at is not None or request.status in _ACCEPTED_STATUSES:
        return True
    if request.status in ("pending", "rejected"):
        return False
    return (
        db.session.scalar(
            select(StatusHistory.id)
            .where(
                StatusHistory.entity_type == "circulation_request",
                StatusHistory.entity_id == request.id,
                StatusHistory.to_status.in_(_ACCEPTED_STATUSES),
            )
            .limit(1)
        )
        is not None
    )


def list_threads(actor) -> list[dict]:
    """只列出当前用户参与的、已经接受的流转线程。"""
    requests = list(
        db.session.scalars(
            select(CirculationRequest)
            .where(
                CirculationRequest.university_id == actor.university_id,
                or_(
                    CirculationRequest.owner_user_id == actor.id,
                    CirculationRequest.requester_user_id == actor.id,
                ),
            )
            .order_by(CirculationRequest.updated_at.desc(), CirculationRequest.id.desc())
            .limit(200)
        ).all()
    )
    rows: list[dict] = []
    for request in requests:
        if not is_request_accepted(request):
            continue
        conversation = _conversation_for_request(request.id)
        counterpart = _counterpart(request, actor.id)
        last_message = None
        unread_count = 0
        if conversation is not None:
            last_message = db.session.scalar(
                select(PrivateMessage)
                .where(PrivateMessage.conversation_id == conversation.id)
                .order_by(PrivateMessage.id.desc())
                .limit(1)
            )
            unread_count = (
                db.session.scalar(
                    select(func.count())
                    .select_from(PrivateMessage)
                    .where(
                        PrivateMessage.conversation_id == conversation.id,
                        PrivateMessage.sender_user_id != actor.id,
                        PrivateMessage.read_at.is_(None),
                    )
                )
                or 0
            )
        blocked_by_me, blocked_me = _block_state(actor.id, counterpart.id)
        rows.append(
            {
                "request": request,
                "counterpart": counterpart,
                "last_message": last_message,
                "unread_count": unread_count,
                "blocked_by_me": blocked_by_me,
                "blocked_me": blocked_me,
            }
        )
    return rows


def get_thread(actor, request_id: int) -> Thread:
    request = _participant_request(actor, request_id)
    if not is_request_accepted(request):
        raise ConflictError("该流转申请尚未被接受，不能发起私聊。")
    counterpart = _counterpart(request, actor.id)
    conversation = _conversation_for_request(request.id)
    messages: list[PrivateMessage] = []
    if conversation is not None:
        messages = list(
            db.session.scalars(
                select(PrivateMessage)
                .where(PrivateMessage.conversation_id == conversation.id)
                .order_by(PrivateMessage.id.desc())
                .limit(500)
            ).all()
        )
        messages.reverse()
    blocked_by_me, blocked_me = _block_state(actor.id, counterpart.id)
    return Thread(
        request=request,
        conversation=conversation,
        counterpart=counterpart,
        messages=messages,
        blocked_by_me=blocked_by_me,
        blocked_me=blocked_me,
    )


def send_message(actor, request_id: int, *, body: str) -> PrivateMessage:
    content = _validate_body(body)
    request = _participant_request(actor, request_id, for_update=True)
    if not is_request_accepted(request):
        raise ConflictError("该流转申请尚未被接受，不能发送消息。")
    counterpart = _counterpart(request, actor.id)
    if any(_block_state(actor.id, counterpart.id)):
        raise ConflictError("当前无法向对方发送消息。")
    conversation = _get_or_create_conversation(request)
    _consume_rate_limit(actor.id)
    message = PrivateMessage(
        university_id=actor.university_id,
        conversation_id=conversation.id,
        sender_user_id=actor.id,
        body=content,
        created_at=datetime.now(UTC),
    )
    db.session.add(message)
    db.session.commit()
    return message


def messages_after(actor, request_id: int, *, after_id: int) -> list[PrivateMessage]:
    request = _participant_request(actor, request_id)
    if not is_request_accepted(request):
        raise NotFoundError("没有找到对应会话。")
    conversation = _conversation_for_request(request.id)
    if conversation is None:
        return []
    return list(
        db.session.scalars(
            select(PrivateMessage)
            .where(
                PrivateMessage.conversation_id == conversation.id,
                PrivateMessage.id > max(after_id, 0),
            )
            .order_by(PrivateMessage.id)
            .limit(100)
        ).all()
    )


def sent_read_receipts(actor, request_id: int) -> dict[int, bool]:
    """供轮询刷新“已读/未读”，不返回对方收到的消息正文。"""
    request = _participant_request(actor, request_id)
    conversation = _conversation_for_request(request.id)
    if conversation is None:
        return {}
    rows = db.session.execute(
        select(PrivateMessage.id, PrivateMessage.read_at)
        .where(
            PrivateMessage.conversation_id == conversation.id,
            PrivateMessage.sender_user_id == actor.id,
        )
        .order_by(PrivateMessage.id.desc())
        .limit(100)
    ).all()
    return {row.id: row.read_at is not None for row in rows}


def mark_read(actor, request_id: int, *, through_message_id: int) -> int:
    request = _participant_request(actor, request_id)
    if not is_request_accepted(request):
        raise NotFoundError("没有找到对应会话。")
    conversation = _conversation_for_request(request.id)
    if conversation is None:
        return 0
    now = datetime.now(UTC)
    result = db.session.execute(
        update(PrivateMessage)
        .where(
            PrivateMessage.conversation_id == conversation.id,
            PrivateMessage.sender_user_id != actor.id,
            PrivateMessage.id <= max(through_message_id, 0),
            PrivateMessage.read_at.is_(None),
        )
        .values(read_at=now)
    )
    cursor_insert = pg_insert(PrivateMessageReadCursor).values(
        conversation_id=conversation.id,
        user_id=actor.id,
        last_read_message_id=max(through_message_id, 0),
        updated_at=now,
    )
    db.session.execute(
        cursor_insert.on_conflict_do_update(
            index_elements=["conversation_id", "user_id"],
            set_={
                "last_read_message_id": func.greatest(
                    PrivateMessageReadCursor.last_read_message_id,
                    max(through_message_id, 0),
                ),
                "updated_at": now,
            },
        )
    )
    db.session.commit()
    return result.rowcount or 0


def block_counterpart(actor, request_id: int) -> None:
    request = _participant_request(actor, request_id)
    if not is_request_accepted(request):
        raise ConflictError("只有已接受流转的双方可以管理私聊拉黑。")
    counterpart = _counterpart(request, actor.id)
    db.session.execute(
        pg_insert(UserMessageBlock)
        .values(
            university_id=actor.university_id,
            blocker_user_id=actor.id,
            blocked_user_id=counterpart.id,
            created_at=datetime.now(UTC),
        )
        .on_conflict_do_nothing(index_elements=["blocker_user_id", "blocked_user_id"])
    )
    db.session.commit()


def unblock_counterpart(actor, request_id: int) -> None:
    request = _participant_request(actor, request_id)
    counterpart = _counterpart(request, actor.id)
    block = db.session.scalar(
        select(UserMessageBlock).where(
            UserMessageBlock.blocker_user_id == actor.id,
            UserMessageBlock.blocked_user_id == counterpart.id,
        )
    )
    if block is not None:
        db.session.delete(block)
        db.session.commit()


def report_message(
    actor, request_id: int, message_id: int, *, reason: str, detail: str = ""
) -> PrivateMessageReport:
    request = _participant_request(actor, request_id)
    conversation = _conversation_for_request(request.id)
    if conversation is None:
        raise NotFoundError("没有找到该消息。")
    message = db.session.scalar(
        select(PrivateMessage).where(
            PrivateMessage.id == message_id,
            PrivateMessage.conversation_id == conversation.id,
        )
    )
    if message is None or message.sender_user_id == actor.id:
        raise NotFoundError("没有找到该消息。")
    if reason not in REPORT_REASON_LABELS:
        raise InputError("请选择举报原因。")
    clean_detail = (detail or "").strip()
    if len(clean_detail) > 500:
        raise InputError("补充说明不能超过 500 字。")
    if db.session.scalar(
        select(PrivateMessageReport.id).where(
            PrivateMessageReport.reporter_user_id == actor.id,
            PrivateMessageReport.message_id == message.id,
        )
    ):
        raise ConflictError("你已经举报过这条消息。")
    report = PrivateMessageReport(
        university_id=actor.university_id,
        conversation_id=conversation.id,
        message_id=message.id,
        reporter_user_id=actor.id,
        reason=reason,
        detail=clean_detail or None,
        status="open",
        created_at=datetime.now(UTC),
    )
    db.session.add(report)
    db.session.flush()
    from app.services.notification_service import record_audit

    record_audit(
        actor_user_id=actor.id,
        university_id=actor.university_id,
        action="private_message.report",
        entity_type="private_message_report",
        entity_id=report.id,
        detail={"reason": reason, "message_id": message.id},
    )
    db.session.commit()
    return report


def list_reports(actor, *, status: str = "open", limit: int = 100) -> list[dict]:
    _require_moderation_role(actor)
    if status not in ("open", "resolved", "dismissed", "all"):
        raise InputError("举报状态筛选无效。")
    stmt = select(PrivateMessageReport).order_by(
        PrivateMessageReport.created_at.desc(), PrivateMessageReport.id.desc()
    )
    if actor.role == "university_admin":
        stmt = stmt.where(PrivateMessageReport.university_id == actor.university_id)
    if status != "all":
        stmt = stmt.where(PrivateMessageReport.status == status)
    reports = list(db.session.scalars(stmt.limit(min(max(limit, 1), 200))).all())
    rows: list[dict] = []
    for report in reports:
        message = db.session.get(PrivateMessage, report.message_id)
        if message is None:
            continue
        rows.append(
            {
                "report": report,
                "message": message,
                "message_body": message.body,
                "reason_label": REPORT_REASON_LABELS.get(report.reason, report.reason),
            }
        )
    return rows


def resolve_report(
    actor, report_id: int, *, decision: str, note: str
) -> PrivateMessageReport:
    _require_moderation_role(actor)
    if decision not in ("resolved", "dismissed"):
        raise InputError("请选择举报处理结果。")
    clean_note = (note or "").strip()
    if not clean_note:
        raise InputError("请填写处理说明。")
    if len(clean_note) > 500:
        raise InputError("处理说明不能超过 500 字。")
    report = db.session.scalar(
        select(PrivateMessageReport)
        .where(PrivateMessageReport.id == report_id)
        .with_for_update()
    )
    if report is None:
        raise NotFoundError("举报记录不存在。")
    if actor.role == "university_admin" and report.university_id != actor.university_id:
        raise NotFoundError("举报记录不存在。")
    if report.status != "open":
        raise ConflictError("该举报已经处理。")
    report.status = decision
    report.reviewed_by_user_id = actor.id
    report.reviewed_at = datetime.now(UTC)
    report.resolution_note = clean_note
    from app.services.notification_service import record_audit

    record_audit(
        actor_user_id=actor.id,
        university_id=report.university_id,
        action="private_message_report.disposition",
        entity_type="private_message_report",
        entity_id=report.id,
        detail={"decision": decision},
    )
    db.session.commit()
    return report


def _participant_request(
    actor, request_id: int, *, for_update: bool = False
) -> CirculationRequest:
    stmt = select(CirculationRequest).where(
        CirculationRequest.id == request_id,
        CirculationRequest.university_id == actor.university_id,
        or_(
            CirculationRequest.owner_user_id == actor.id,
            CirculationRequest.requester_user_id == actor.id,
        ),
    )
    if for_update:
        stmt = stmt.with_for_update()
    request = db.session.scalar(stmt)
    if request is None:
        raise NotFoundError("没有找到对应流转。")
    return request


def _counterpart(request: CirculationRequest, actor_id: int) -> User:
    other_id = (
        request.owner_user_id
        if request.requester_user_id == actor_id
        else request.requester_user_id
    )
    user = db.session.get(User, other_id)
    if user is None or user.university_id != request.university_id:
        raise NotFoundError("没有找到对方账号。")
    return user


def _conversation_for_request(request_id: int) -> PrivateConversation | None:
    return db.session.scalar(
        select(PrivateConversation).where(
            PrivateConversation.circulation_request_id == request_id
        )
    )


def _get_or_create_conversation(request: CirculationRequest) -> PrivateConversation:
    conversation = _conversation_for_request(request.id)
    if conversation is not None:
        return conversation
    low_id, high_id = sorted((request.requester_user_id, request.owner_user_id))
    conversation = PrivateConversation(
        university_id=request.university_id,
        circulation_request_id=request.id,
        participant_low_user_id=low_id,
        participant_high_user_id=high_id,
        created_at=datetime.now(UTC),
    )
    db.session.add(conversation)
    db.session.flush()
    return conversation


def _block_state(first_user_id: int, second_user_id: int) -> tuple[bool, bool]:
    blocked_by_first = db.session.scalar(
        select(UserMessageBlock.id)
        .where(
            UserMessageBlock.blocker_user_id == first_user_id,
            UserMessageBlock.blocked_user_id == second_user_id,
        )
        .limit(1)
    )
    blocked_by_second = db.session.scalar(
        select(UserMessageBlock.id)
        .where(
            UserMessageBlock.blocker_user_id == second_user_id,
            UserMessageBlock.blocked_user_id == first_user_id,
        )
        .limit(1)
    )
    return blocked_by_first is not None, blocked_by_second is not None


def _validate_body(body: str) -> str:
    content = (body or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not content:
        raise InputError("消息不能为空。")
    if len(content) > MESSAGE_MAX_LENGTH:
        raise InputError(f"单条消息不能超过 {MESSAGE_MAX_LENGTH} 字。")
    if any(ord(char) < 32 and char not in ("\n", "\t") for char in content):
        raise InputError("消息包含不支持的控制字符。")
    return content


def _consume_rate_limit(user_id: int) -> None:
    now = datetime.now(UTC)
    db.session.execute(
        pg_insert(PrivateMessageRateLimit)
        .values(
            user_id=user_id,
            window_started_at=now,
            sent_count=0,
            updated_at=now,
        )
        .on_conflict_do_nothing(index_elements=["user_id"])
    )
    bucket = db.session.scalar(
        select(PrivateMessageRateLimit)
        .where(PrivateMessageRateLimit.user_id == user_id)
        .with_for_update()
    )
    if bucket.window_started_at + MESSAGE_RATE_WINDOW <= now:
        bucket.window_started_at = now
        bucket.sent_count = 0
    if bucket.sent_count >= MESSAGE_RATE_LIMIT:
        db.session.rollback()
        raise TooManyRequestsError("发送过于频繁，请一分钟后再试。")
    bucket.sent_count += 1
    bucket.updated_at = now


def _require_moderation_role(actor) -> None:
    if getattr(actor, "role", None) not in ("platform_admin", "university_admin"):
        raise PermissionDeniedError("当前身份无法处理私聊举报。")

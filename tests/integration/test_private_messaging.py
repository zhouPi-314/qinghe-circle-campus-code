"""私聊权限、轮询、已读、拉黑、举报与限流。"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from app import db
from app.core.errors import ConflictError, NotFoundError, TooManyRequestsError
from app.models.circulation import CirculationRequest
from app.models.messaging import PrivateMessage
from app.models.user import User
from app.services import messaging_service
from app.services.auth_service import hash_password
from tests.fixtures.helpers import (
    create_campus,
    create_category,
    create_item,
    create_platform_admin,
    create_student_user,
    create_university,
)

pytestmark = pytest.mark.integration


def _world():
    university = create_university()
    campus = create_campus(university)
    owner = create_student_user(
        university, campus, student_no="2026101", phone="13900006101", nickname="出借方甲"
    )
    requester = create_student_user(
        university, campus, student_no="2026102", phone="13900006102", nickname="借用方乙"
    )
    outsider = create_student_user(
        university, campus, student_no="2026103", phone="13900006103", nickname="无关方丙"
    )
    category = create_category()
    item = create_item(owner, category.id, campus.id, title="私聊测试台灯")
    request = CirculationRequest(
        university_id=university.id,
        item_id=item.id,
        requester_user_id=requester.id,
        owner_user_id=owner.id,
        mode="borrow",
        status="pending",
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    db.session.add(request)
    db.session.commit()
    return university, owner, requester, outsider, request


def _accept(request):
    request.status = "accepted"
    request.accepted_at = datetime.now(UTC)
    request.responded_at = request.accepted_at
    db.session.commit()


def test_only_accepted_parties_can_message_and_read_receipts_work(app):
    with app.app_context():
        _university, owner, requester, outsider, request = _world()
        with pytest.raises(ConflictError):
            messaging_service.send_message(owner, request.id, body="尚未接受")
        with pytest.raises(NotFoundError):
            messaging_service.get_thread(outsider, request.id)

        _accept(request)
        message = messaging_service.send_message(owner, request.id, body="明天下课后交接")
        thread = messaging_service.get_thread(requester, request.id)
        assert [row.id for row in thread.messages] == [message.id]
        assert thread.can_send

        marked = messaging_service.mark_read(
            requester, request.id, through_message_id=message.id
        )
        assert marked == 1
        db.session.expire_all()
        assert db.session.get(PrivateMessage, message.id).read_at is not None
        assert messaging_service.sent_read_receipts(owner, request.id) == {message.id: True}
        assert messaging_service.messages_after(
            requester, request.id, after_id=message.id
        ) == []


def test_block_is_bidirectional_for_sending_and_can_be_removed(app):
    with app.app_context():
        _university, owner, requester, _outsider, request = _world()
        _accept(request)
        messaging_service.block_counterpart(requester, request.id)
        with pytest.raises(ConflictError):
            messaging_service.send_message(requester, request.id, body="被自己拉黑")
        with pytest.raises(ConflictError):
            messaging_service.send_message(owner, request.id, body="被对方拉黑")
        assert messaging_service.get_thread(requester, request.id).blocked_by_me
        assert messaging_service.get_thread(owner, request.id).blocked_me

        messaging_service.unblock_counterpart(requester, request.id)
        assert messaging_service.send_message(owner, request.id, body="恢复沟通").body


def test_report_contains_only_reported_message_and_has_moderation_flow(app):
    with app.app_context():
        university, owner, requester, outsider, request = _world()
        _accept(request)
        message = messaging_service.send_message(owner, request.id, body="请先转账验证身份")
        with pytest.raises(NotFoundError):
            messaging_service.report_message(
                outsider, request.id, message.id, reason="fraud"
            )
        with pytest.raises(NotFoundError):
            messaging_service.report_message(
                owner, request.id, message.id, reason="fraud"
            )
        report = messaging_service.report_message(
            requester,
            request.id,
            message.id,
            reason="fraud",
            detail="要求在平台外先付款",
        )
        admin, _ = create_platform_admin()
        rows = messaging_service.list_reports(admin)
        assert len(rows) == 1
        assert rows[0]["message_body"] == "请先转账验证身份"
        assert rows[0]["report"].university_id == university.id
        result = messaging_service.resolve_report(
            admin, report.id, decision="resolved", note="已记录并提醒用户停止交易"
        )
        assert result.status == "resolved"
        assert messaging_service.list_reports(admin) == []


def test_university_admin_can_only_resolve_reports_from_own_school(app):
    with app.app_context():
        university, owner, requester, _outsider, request = _world()
        _accept(request)
        message = messaging_service.send_message(owner, request.id, body="待处理举报")
        report = messaging_service.report_message(
            requester, request.id, message.id, reason="privacy"
        )
        other_university = create_university(code="510999", name="另一所大学")
        other_admin = User(
            university_id=other_university.id,
            login_name="other-school-admin",
            password_hash=hash_password("manager1"),
            nickname="另一校管理员",
            role="university_admin",
            status="active",
            created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
        )
        own_admin = User(
            university_id=university.id,
            login_name="own-school-admin",
            password_hash=hash_password("manager1"),
            nickname="本校管理员",
            role="university_admin",
            status="active",
            created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
        )
        db.session.add_all([other_admin, own_admin])
        db.session.commit()

        assert messaging_service.list_reports(other_admin) == []
        with pytest.raises(NotFoundError):
            messaging_service.resolve_report(
                other_admin, report.id, decision="resolved", note="越权尝试"
            )
        result = messaging_service.resolve_report(
            own_admin, report.id, decision="resolved", note="本校处理完成"
        )
        assert result.status == "resolved"


def test_message_rate_limit_is_twenty_per_minute(app):
    with app.app_context():
        _university, owner, _requester, _outsider, request = _world()
        _accept(request)
        for index in range(20):
            messaging_service.send_message(owner, request.id, body=f"正常消息 {index}")
        with pytest.raises(TooManyRequestsError):
            messaging_service.send_message(owner, request.id, body="第二十一条")
        assert (
            len(
                db.session.scalars(
                    select(PrivateMessage).where(
                        PrivateMessage.sender_user_id == owner.id
                    )
                ).all()
            )
            == 20
        )


def test_http_thread_poll_ignores_uploaded_files_and_sets_private_cache(app, client):
    with app.app_context():
        _university, owner, requester, _outsider, request = _world()
        _accept(request)
        owner_id, request_id = owner.id, request.id
    with client.session_transaction() as session:
        session["auth.user_id"] = owner_id
        session["auth.csrf_token"] = "csrf-test"
    rejected = client.post(
        f"/messages/requests/{request_id}/send",
        data={
            "csrf_token": "csrf-test",
            "body": "这段不应保存",
            "private_file": (__import__("io").BytesIO(b"secret-file"), "secret.txt"),
        },
        content_type="multipart/form-data",
    )
    assert rejected.status_code == 302
    with app.app_context():
        assert (
            db.session.scalar(
                select(PrivateMessage.id).where(
                    PrivateMessage.sender_user_id == owner_id
                )
            )
            is None
        )
    response = client.post(
        f"/messages/requests/{request_id}/send",
        data={"csrf_token": "csrf-test", "body": "只保存这段文字"},
    )
    assert response.status_code == 302
    page = client.get(f"/messages/requests/{request_id}")
    assert page.status_code == 200
    assert page.headers["Cache-Control"] == "private, no-store"
    assert "只保存这段文字" in page.get_data(as_text=True)
    with app.app_context():
        stored = db.session.scalar(
            select(PrivateMessage).where(
                PrivateMessage.sender_user_id == owner_id
            )
        )
        message_id = stored.id
        assert stored.body == "只保存这段文字"
        assert not hasattr(stored, "attachment_object_key")
    poll = client.get(
        f"/messages/requests/{request_id}/poll?after_id=0",
        headers={"Accept": "application/json"},
    )
    assert poll.status_code == 200
    assert poll.get_json()["messages"][0]["id"] == message_id
    assert poll.headers["Cache-Control"] == "private, no-store"

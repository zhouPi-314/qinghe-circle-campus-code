"""私聊页面、轮询与安全操作路由。"""

from __future__ import annotations

from flask import Blueprint, flash, g, jsonify, redirect, render_template, request, url_for

from app.core.display import fmt_dt
from app.core.errors import ConflictError, InputError, TooManyRequestsError
from app.core.permissions import login_required
from app.services import messaging_service

bp = Blueprint("messages", __name__, url_prefix="/messages")


@bp.after_request
def _private_cache(response):
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@bp.get("")
@login_required
def inbox():
    return render_template(
        "messages/inbox.html", threads=messaging_service.list_threads(g.current_user)
    )


@bp.get("/requests/<int:request_id>")
@login_required
def thread(request_id: int):
    data = messaging_service.get_thread(g.current_user, request_id)
    return render_template(
        "messages/thread.html",
        thread=data,
        report_reasons=messaging_service.REPORT_REASON_LABELS,
    )


@bp.post("/requests/<int:request_id>/send")
@login_required
def send(request_id: int):
    if request.files:
        flash("私聊仅支持文字，不接收文件。", "error")
        return redirect(url_for("messages.thread", request_id=request_id))
    try:
        messaging_service.send_message(
            g.current_user, request_id, body=request.form.get("body", "")
        )
    except (InputError, ConflictError, TooManyRequestsError) as err:
        flash(err.message, "error")
    return redirect(url_for("messages.thread", request_id=request_id))


@bp.post("/requests/<int:request_id>/read")
@login_required
def mark_read(request_id: int):
    count = messaging_service.mark_read(
        g.current_user,
        request_id,
        through_message_id=request.form.get("through_message_id", type=int) or 0,
    )
    if request.accept_mimetypes.best == "application/json":
        return jsonify({"marked": count})
    return redirect(url_for("messages.thread", request_id=request_id))


@bp.get("/requests/<int:request_id>/poll")
@login_required
def poll(request_id: int):
    after_id = max(request.args.get("after_id", type=int) or 0, 0)
    rows = messaging_service.messages_after(
        g.current_user, request_id, after_id=after_id
    )
    receipts = messaging_service.sent_read_receipts(g.current_user, request_id)
    return jsonify(
        {
            "messages": [
                {
                    "id": row.id,
                    "is_mine": row.sender_user_id == g.current_user.id,
                    "body": row.body,
                    "created_at": fmt_dt(row.created_at),
                    "is_read": row.read_at is not None,
                }
                for row in rows
            ],
            "read_receipts": {str(key): value for key, value in receipts.items()},
        }
    )


@bp.post("/requests/<int:request_id>/block")
@login_required
def block(request_id: int):
    try:
        messaging_service.block_counterpart(g.current_user, request_id)
    except (InputError, ConflictError) as err:
        flash(err.message, "error")
    else:
        flash("已拉黑对方。你们之间不能继续发送私聊消息。", "success")
    return redirect(url_for("messages.thread", request_id=request_id))


@bp.post("/requests/<int:request_id>/unblock")
@login_required
def unblock(request_id: int):
    messaging_service.unblock_counterpart(g.current_user, request_id)
    flash("已取消拉黑。", "success")
    return redirect(url_for("messages.thread", request_id=request_id))


@bp.post("/requests/<int:request_id>/report")
@login_required
def report(request_id: int):
    try:
        messaging_service.report_message(
            g.current_user,
            request_id,
            request.form.get("message_id", type=int) or 0,
            reason=request.form.get("reason", ""),
            detail=request.form.get("detail", ""),
        )
    except (InputError, ConflictError) as err:
        flash(err.message, "error")
    else:
        flash("举报已提交给管理员。请保留当前账号，不要继续与对方交易。", "success")
    return redirect(url_for("messages.thread", request_id=request_id))

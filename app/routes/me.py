"""个人资料路由：登录用户查看资料、学院专业与头像。"""

from __future__ import annotations

from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from app.core import auth as session_auth
from app.core.errors import InputError
from app.core.permissions import login_required
from app.services import auth_service, directory_service, profile_service
from app.services.profile_service import MAX_AVATAR_BYTES

bp = Blueprint("me", __name__, url_prefix="/me")


@bp.get("/profile")
@login_required
def profile():
    """个人资料页：昵称、角色标签与登录账号。"""
    user = g.current_user
    account = user.student_no or user.login_name or ""
    placement = (
        directory_service.student_placement(user.id) if user.role == "student" else None
    )
    return render_template(
        "me/profile.html", user=user, account=account, placement=placement
    )


@bp.post("/profile/avatar")
@login_required
def update_avatar():
    upload = request.files.get("avatar")
    if upload is None or not upload.filename:
        flash("请选择头像文件。", "error")
        return redirect(url_for("me.profile"))
    try:
        profile_service.update_avatar(
            g.current_user,
            content=upload.read(MAX_AVATAR_BYTES + 1),
            content_type=upload.mimetype or "",
        )
    except InputError as err:
        flash(err.message, "error")
    else:
        flash("头像已更新。", "success")
    return redirect(url_for("me.profile"))


@bp.post("/profile/avatar/remove")
@login_required
def remove_avatar():
    try:
        profile_service.remove_avatar(g.current_user)
    except InputError as err:
        flash(err.message, "error")
    else:
        flash("头像已移除。", "success")
    return redirect(url_for("me.profile"))


@bp.route("/password", methods=["GET", "POST"])
@login_required
def password():
    field_errors: dict[str, str] = {}
    if request.method == "POST":
        current_password = request.form.get("current_password", "")
        new_password = request.form.get("new_password", "")
        if new_password != request.form.get("new_password_confirm", ""):
            field_errors["new_password_confirm"] = "两次输入的新密码不一致。"
            return (
                render_template("me/password.html", field_errors=field_errors),
                400,
            )
        try:
            auth_service.change_password(
                g.current_user,
                current_password=current_password,
                new_password=new_password,
            )
        except InputError as err:
            return (
                render_template(
                    "me/password.html",
                    field_errors=err.field_errors
                    or {"current_password": err.message},
                ),
                400,
            )
        session_auth.logout_user()
        flash("密码已更新，请使用新密码重新登录。", "success")
        return redirect(url_for("auth.identity"))
    return render_template("me/password.html", field_errors=field_errors)

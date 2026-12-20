"""认证路由：身份选择、学生学校校区选择、注册、密码登录、退出。

路由只解析请求和输出模板（工程标准第 3 节）；
业务规则在 app/services/auth_service.py。

next 闭环（SRS 异常需求：未登录访问 → 跳转登录并保留目标页）：
next 参数贯穿 身份选择 → 学校校区选择 → 登录 → 登录后落点，
只允许站内相对路径，防止开放重定向。
"""

from __future__ import annotations

import secrets
import time

from flask import (
    Blueprint,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from app.core import auth as session_auth
from app.core.captcha import issue_captcha, verify_captcha
from app.core.errors import InputError
from app.core.security_monitor import trusted_client_ip
from app.core.sms import SmsProviderError
from app.core.turnstile import TurnstileError, verify_turnstile
from app.services import auth_service

bp = Blueprint("auth", __name__, url_prefix="/auth")
_REGISTRATION_FORM_TOKEN = "auth.registration_form_token"

_IDENTITY_ROLES = {
    "student": "在校学生",
    "station_manager": "公益管理员",
    "platform_admin": "平台管理员",
    "university_admin": "校级管理员",
}

_IDENTITY_COPY = {
    "student": {
        "intro": "登录后查看本校物品、申请与公益项目。",
        "account_label": "学号或手机号",
        "account_placeholder": "请输入学号或手机号",
        "context_label": "学生登录范围",
        "context_text": "首次登录需先选择学校与校区。",
        "footnote": "还没有账号？",
        "footnote_link_label": "前往学生注册",
        "footnote_endpoint": "auth.register",
    },
    "station_manager": {
        "intro": "登录后处理回收验收、公益捐赠核验与回执登记。",
        "account_label": "登录账号",
        "account_placeholder": "请输入登录账号",
        "context_label": "账号说明",
        "context_text": "公益管理员账号由平台管理员导入，不提供注册入口。",
        "footnote": "账号由平台管理员统一配置，不提供注册入口。",
    },
    "platform_admin": {
        "intro": "登录后继续处理校园物品的发布、申请与交接。",
        "account_label": "登录账号",
        "account_placeholder": "请输入登录账号",
        "context_label": "账号说明",
        "context_text": "管理员账号由平台统一配置，不提供注册入口。",
        "footnote": "账号由平台管理员统一配置，不提供注册入口。",
    },
    "university_admin": {
        "intro": "登录后进入本校管理范围，不能跨校操作。",
        "account_label": "登录账号",
        "account_placeholder": "请输入登录账号",
        "context_label": "账号说明",
        "context_text": "校级管理员账号由平台管理员导入，不提供注册入口。",
        "footnote": "账号由平台管理员统一配置，不提供注册入口。",
    },
}


def _identity_config(campus_display: str | None = None) -> dict[str, dict[str, object]]:
    """登录页身份切换的展示文案；不包含账号或权限判断。"""
    config: dict[str, dict[str, str | None]] = {}
    for role, label in _IDENTITY_ROLES.items():
        copy = dict(_IDENTITY_COPY[role])
        footnote_endpoint = copy.pop("footnote_endpoint", None)
        if role == "student" and campus_display:
            copy["context_text"] = campus_display
        config[role] = {
            "label": label,
            **copy,
            "context_action_url": url_for("auth.student_context") if role == "student" else None,
            "context_action_label": "重新选择学校与校区" if campus_display else "先选择学校与校区",
            "registration_ready": role == "student" and bool(campus_display),
            "footnote_url": url_for(footnote_endpoint) if footnote_endpoint else None,
        }
    return config


def _safe_target(raw: str | None) -> str | None:
    """校验 next 目标：仅接受站内相对路径（拒绝外链与协议相对地址）。"""
    if not raw:
        return None
    target = raw.strip()
    if target.startswith("/") and not target.startswith("//") and "\\" not in target:
        return target
    return None


def _target_from_request() -> str | None:
    return _safe_target(request.values.get("next"))


def _redirect_with_next(endpoint: str, target: str | None, **kwargs):
    if target:
        return redirect(url_for(endpoint, next=target, **kwargs))
    return redirect(url_for(endpoint, **kwargs))


def _wants_json() -> bool:
    return request.accept_mimetypes.best == "application/json"


def _registration_challenge_context() -> dict:
    return {
        "registration_verification_id": session.get(
            auth_service.SESSION_REGISTRATION_VERIFICATION_ID
        ),
        "registration_verification_token": session.get(_REGISTRATION_FORM_TOKEN),
        "registration_resend_after": session.get(
            auth_service.SESSION_REGISTRATION_RESEND_AFTER, 0
        ),
        "registration_mock_code": session.get(
            auth_service.SESSION_REGISTRATION_MOCK_CODE
        ),
    }


def _login_verification_context() -> dict[str, object]:
    """Expose only public verification settings to the login template."""
    enabled = bool(current_app.config.get("LOGIN_VERIFICATION_ENABLED", True))
    config = current_app.config.get("APP_CONFIG")
    site_key = config.turnstile_site_key if config and config.turnstile_configured else None
    return {
        "login_verification_enabled": enabled,
        "login_verification_mode": "turnstile" if site_key else "captcha",
        "turnstile_site_key": site_key,
    }


def _render_login(
    *,
    role: str | None,
    target: str | None,
    field_errors: dict[str, str],
    identifier_value: str,
    guest_notice: bool = False,
    status: int = 200,
):
    campus_display = _student_context_display()
    response = render_template(
        "auth/login.html",
        role=role,
        role_display=_IDENTITY_ROLES.get(role, "未选择身份"),
        roles=_IDENTITY_ROLES,
        identity_config=_identity_config(campus_display),
        field_errors=field_errors,
        identifier_value=identifier_value,
        campus_display=campus_display,
        next_target=target,
        guest_notice=guest_notice,
        **_login_verification_context(),
    )
    return (response, status) if status != 200 else response


def _verify_login_challenge() -> str | None:
    """Return a user-facing verification error, or None when verification passes."""
    if not current_app.config.get("LOGIN_VERIFICATION_ENABLED", True):
        return None
    config = current_app.config.get("APP_CONFIG")
    if config and config.turnstile_configured:
        try:
            verify_turnstile(
                config,
                request.form.get("cf-turnstile-response", ""),
                remote_ip=trusted_client_ip(),
            )
        except TurnstileError as err:
            return str(err)
        return None
    if not verify_captcha(
        session,
        request.form.get("verification_answer", ""),
        purpose="login",
    ):
        return "安全验证未通过，请重新输入验证码。"
    return None


@bp.route("/identity", methods=["GET", "POST"])
def identity():
    """选择登录身份（BR-044）：学生进入学校校区选择，其余进入各自登录界面。"""
    target = _target_from_request()
    if request.method == "POST":
        role = request.form.get("role", "")
        if role not in _IDENTITY_ROLES:
            raise InputError("请选择有效的登录身份。")
        session_auth.set_identity_role(role)
        if role == "student":
            return _redirect_with_next("auth.student_context", target)
        return _redirect_with_next("auth.login", target)
    return _render_login(
        role=session_auth.get_identity_role(),
        target=target,
        field_errors={},
        identifier_value="",
        guest_notice=request.values.get("guest") == "1",
    )


@bp.post("/select-role")
def select_identity():
    """实时身份切换：只写入会话身份，不发业务请求，也不触发页面跳转。"""
    role = request.form.get("role", "").strip()
    if role not in _IDENTITY_ROLES:
        raise InputError("请选择有效的登录身份。")
    session_auth.set_identity_role(role)
    return jsonify({"ok": True, "role": role})


@bp.route("/student-context", methods=["GET", "POST"])
def student_context():
    """学生选择学校与校区（FR-A08）；单校区高校校区显示学校全称。"""
    target = _target_from_request()
    if session_auth.get_identity_role() != "student":
        return _redirect_with_next("auth.identity", target)

    context = auth_service.get_student_context()

    if request.method == "POST":
        try:
            university_id = int(request.form.get("university_id", ""))
            campus_id = int(request.form.get("campus_id", ""))
        except ValueError:
            raise InputError(
                "请选择学校和校区。", field_errors={"campus_id": "请选择学校和校区。"}
            ) from None

        university = next((u for u in context["universities"] if u["id"] == university_id), None)
        if university is None:
            raise InputError("所选学校不存在或已停用，请重新选择。")
        campus = next((c for c in university["campuses"] if c["id"] == campus_id), None)
        if campus is None:
            raise InputError("所选校区不存在或已停用，请重新选择。")

        session_auth.set_student_context(university_id, campus_id)
        return _redirect_with_next("auth.login", target)

    return render_template(
        "auth/student_context.html",
        universities=context["universities"],
        selected_university_id=session.get(session_auth.SESSION_UNIVERSITY_ID),
        selected_campus_id=session.get(session_auth.SESSION_CAMPUS_ID),
        next_target=target,
    )


@bp.route("/login", methods=["GET", "POST"])
def login():
    """按所选身份进入对应登录界面（BR-044）。

    - 学生：学号或手机号 + 密码，账号必须属于所选学校；
    - 公益管理员 / 平台管理员 / 校级管理员：login_name + 密码，无注册入口；
    - 登录成功后回到 next 指定的站内目标页。
    """
    target = _target_from_request()
    role = session_auth.get_identity_role()
    guest_notice = request.values.get("guest") == "1"

    field_errors: dict[str, str] = {}
    identifier_value = ""

    if request.method == "POST":
        submitted_role = request.form.get("role", "").strip()
        if submitted_role:
            if submitted_role not in _IDENTITY_ROLES:
                raise InputError("请选择有效的登录身份。")
            role = submitted_role
            session_auth.set_identity_role(role)
        if role is None:
            from flask import flash

            flash("未选择身份，请先在右上角选择登录身份。", "error")
            return _render_login(
                role=None,
                target=target,
                field_errors={},
                identifier_value="",
                guest_notice=guest_notice,
                status=400,
            )
        if role == "student" and session.get(session_auth.SESSION_UNIVERSITY_ID) is None:
            # 学生必须先选择学校与校区（BR-044、FR-A08）
            return _redirect_with_next("auth.student_context", target)

        verification_error = _verify_login_challenge()
        if verification_error:
            field_errors["verification"] = verification_error
            return _render_login(
                role=role,
                target=target,
                field_errors=field_errors,
                identifier_value=request.form.get("identifier", ""),
                guest_notice=guest_notice,
                status=400,
            )

        identifier_value = request.form.get("identifier", "")
        password = request.form.get("password", "")
        student_university_id = (
            session.get(session_auth.SESSION_UNIVERSITY_ID) if role == "student" else None
        )
        try:
            user = auth_service.authenticate_password(
                role=role,
                identifier=identifier_value,
                password=password,
                student_university_id=student_university_id,
            )
            session_auth.login_user(user.id)
            return redirect(target or url_for("main.index"))
        except InputError as err:
            field_errors = err.field_errors
            if not field_errors:
                # 非字段级错误在页面顶部提示
                from flask import flash

                flash(err.message, "error")

    return _render_login(
        role=role,
        target=target,
        field_errors=field_errors,
        identifier_value=identifier_value,
        guest_notice=guest_notice,
    )


@bp.get("/login/captcha.png")
def login_captcha():
    """Issue the local fallback challenge used when Turnstile is not configured."""
    config = current_app.config.get("APP_CONFIG")
    if config and config.turnstile_configured:
        return "", 404
    image = issue_captcha(session, purpose="login")
    response = current_app.response_class(image, mimetype="image/png")
    response.headers["Cache-Control"] = "no-store"
    return response


@bp.route("/register", methods=["GET", "POST"])
def register():
    """在校学生名单核验注册（BR-005、FR-A01 ~ FR-A03）。

    姓名、学院、专业、年级、班级和校区由名单带入，页面不提供编辑；
    注册成功后前往登录页（保留 next 目标）。
    """
    target = _target_from_request()
    if session_auth.get_identity_role() != "student":
        return _redirect_with_next("auth.identity", target)

    from flask import session

    university_id = session.get(session_auth.SESSION_UNIVERSITY_ID)
    campus_id = session.get(session_auth.SESSION_CAMPUS_ID)
    if university_id is None or campus_id is None:
        return _redirect_with_next("auth.student_context", target)

    context = auth_service.get_student_context()
    university = next((u for u in context["universities"] if u["id"] == university_id), None)
    if university is None:
        return _redirect_with_next("auth.student_context", target)

    field_errors: dict[str, str] = {}

    if request.method == "POST":
        form = {
            "student_no": request.form.get("student_no", ""),
            "phone": request.form.get("phone", ""),
            "password": request.form.get("password", ""),
            "password_confirm": request.form.get("password_confirm", ""),
            "verification_request_id": request.form.get("verification_request_id", ""),
            "sms_code": request.form.get("sms_code", ""),
        }
        try:
            session_verification_id = session.get(
                auth_service.SESSION_REGISTRATION_VERIFICATION_ID
            )
            session_form_token = session.get(_REGISTRATION_FORM_TOKEN)
            if (
                not session_verification_id
                or not session_form_token
                or form["verification_request_id"] != session_form_token
            ):
                raise InputError(
                    "请先获取并输入短信验证码。",
                    field_errors={"sms_code": "请先获取并输入短信验证码。"},
                )
            if form["password"] != form["password_confirm"]:
                raise InputError(
                    "两次输入的密码不一致。",
                    field_errors={"password_confirm": "两次输入的密码不一致。"},
                )
            user = auth_service.register_student(
                university_id=university_id,
                campus_id=campus_id,
                student_no=form["student_no"],
                phone=form["phone"],
                password=form["password"],
                verification_request_id=int(session_verification_id),
                sms_code=form["sms_code"],
            )
            session_auth.set_student_context(university_id, user.campus_id)
            session.pop(_REGISTRATION_FORM_TOKEN, None)
            from flask import flash

            flash("注册成功，请使用学号或手机号登录。", "success")
            return _redirect_with_next("auth.login", target)
        except InputError as err:
            field_errors = err.field_errors
            if not field_errors:
                from flask import flash

                flash(err.message, "error")

    response = render_template(
        "auth/register.html",
        university=university,
        campus_display=_student_context_display(),
        field_errors=field_errors,
        form=request.form if request.method == "POST" else {},
        next_target=target,
        **_registration_challenge_context(),
    )
    return (response, 400) if request.method == "POST" and field_errors else response


@bp.get("/register/captcha.png")
def register_captcha():
    """Issue a one-time registration captcha image."""
    if session_auth.get_identity_role() != "student":
        return "", 403
    image = issue_captcha(session)
    response = current_app.response_class(image, mimetype="image/png")
    response.headers["Cache-Control"] = "no-store"
    return response


@bp.post("/register/sms-code")
def register_sms_code():
    """Request a registration SMS code without exposing roster membership."""
    if session_auth.get_identity_role() != "student":
        if _wants_json():
            return jsonify({"message": "请重新选择学生身份。"}), 403
        return _redirect_with_next("auth.identity", _target_from_request())

    university_id = session.get(session_auth.SESSION_UNIVERSITY_ID)
    campus_id = session.get(session_auth.SESSION_CAMPUS_ID)
    if university_id is None or campus_id is None:
        if _wants_json():
            return jsonify({"message": "请先选择学校与校区。"}), 400
        return _redirect_with_next("auth.student_context", _target_from_request())

    try:
        result = auth_service.request_registration_code(
            university_id=university_id,
            campus_id=campus_id,
            student_no=request.form.get("student_no", ""),
            phone=request.form.get("phone", ""),
            captcha_answer=request.form.get("captcha", ""),
            request_ip=trusted_client_ip(),
        )
    except InputError as err:
        if _wants_json():
            return jsonify(
                {"message": err.message, "field_errors": err.field_errors}
            ), 400
        for message in err.field_errors.values():
            flash(message, "error")
        if not err.field_errors:
            flash(err.message, "error")
        return _redirect_with_next("auth.register", _target_from_request())
    except SmsProviderError as err:
        if _wants_json():
            return jsonify({"message": str(err)}), 503
        flash(str(err), "error")
        return _redirect_with_next("auth.register", _target_from_request())

    form_token = secrets.token_urlsafe(18)
    session[_REGISTRATION_FORM_TOKEN] = form_token
    if _wants_json():
        payload = {
            "message": result["message"],
            "verification_token": form_token,
            "resend_after": float(
                session.get(
                    auth_service.SESSION_REGISTRATION_RESEND_AFTER,
                    time.time() + auth_service.REGISTRATION_CODE_COOLDOWN_SECONDS,
                )
            ),
        }
        mock_code = session.get(auth_service.SESSION_REGISTRATION_MOCK_CODE)
        if mock_code and not getattr(
            current_app.config.get("APP_CONFIG"), "vercel_env", None
        ) == "production":
            payload["mock_code"] = mock_code
        return jsonify(payload), 202

    flash(result["message"], "success")
    return _redirect_with_next("auth.register", _target_from_request())


@bp.post("/logout")
def logout():
    session_auth.logout_user()
    return redirect(url_for("auth.login"))


def _student_context_display() -> str | None:
    """学生登录页展示已选学校和校区文案。"""
    if session_auth.get_identity_role() != "student":
        return None
    university_id = session.get(session_auth.SESSION_UNIVERSITY_ID)
    if university_id is None:
        return None
    context = auth_service.get_student_context()
    university = next((u for u in context["universities"] if u["id"] == university_id), None)
    if university is None:
        return None
    campus_id = session.get(session_auth.SESSION_CAMPUS_ID)
    campus = next((c for c in university["campuses"] if c["id"] == campus_id), None)
    if campus and not university["single_campus"]:
        return f"{university['name']} · {campus['name']}"
    return university["name"]

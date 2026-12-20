"""主路由：首页与健康检查。"""

from __future__ import annotations

from flask import Blueprint, current_app, g, jsonify, render_template
from sqlalchemy import text

from app import db

bp = Blueprint("main", __name__)


@bp.get("/")
def index():
    """首页：游客查看平台介绍，登录用户进入个人工作区。"""
    if g.current_user is None:
        return render_template("landing.html")
    return render_template("home.html", user=g.current_user)


@bp.get("/health")
def health():
    """健康检查：验证应用与数据库连接。不输出任何敏感信息。"""
    checks = {"app": "ok"}
    db_status = "ok"
    status_code = 200
    try:
        db.session.execute(text("SELECT 1"))
    except Exception:
        db.session.rollback()
        db_status = "unavailable"
        status_code = 503
    checks["database"] = db_status
    overall = "ok" if db_status == "ok" else "degraded"
    return jsonify({"status": overall, "checks": checks}), status_code


@bp.get("/favicon.ico")
def favicon():
    """部分浏览器会直接请求根目录图标，复用项目内的 SVG 标记。"""
    return current_app.send_static_file("favicon.svg")

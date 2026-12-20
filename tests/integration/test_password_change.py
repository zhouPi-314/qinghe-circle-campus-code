"""账号改密与管理员首次登录闭环。"""

from __future__ import annotations

import pytest

from app.core.permissions import to_current_user
from app.services import auth_service
from tests.fixtures.helpers import (
    create_platform_admin,
    create_university,
    db_add,
)
from tests.integration.test_register_and_login import get_csrf_token

pytestmark = pytest.mark.integration


def test_change_password_rejects_wrong_current_password(app):
    with app.app_context():
        user, _ = create_platform_admin(login_name="password-owner", password="oldpass1")
        with pytest.raises(auth_service.InputError, match="当前密码"):
            auth_service.change_password(
                to_current_user(user),
                current_password="wrongpass1",
                new_password="newpass1",
            )


def test_change_password_updates_hash_and_allows_only_new_password(app):
    with app.app_context():
        user, _ = create_platform_admin(login_name="password-owner", password="oldpass1")
        auth_service.change_password(
            to_current_user(user),
            current_password="oldpass1",
            new_password="newpass1",
        )
        assert auth_service.check_password(user.password_hash, "newpass1")
        assert not auth_service.check_password(user.password_hash, "oldpass1")
        assert user.password_must_change is False


def test_managed_account_requires_password_change_after_import(app):
    with app.app_context():
        admin, _ = create_platform_admin(login_name="password-admin", password="adminpass1")
        university = create_university()
        created = auth_service.import_managed_accounts(
            to_current_user(admin),
            university_id=university.id,
            login_name="first-login-manager",
            role="station_manager",
            password="initial1",
            nickname="首次登录管理员",
        )
        assert created.password_must_change is True


def test_forced_password_change_blocks_other_pages_until_complete(client, app):
    with app.app_context():
        user, _ = create_platform_admin(login_name="must-change", password="initial1")
        user.password_must_change = True
        db_add(user)

    page = client.get("/auth/identity").get_data(as_text=True)
    client.post(
        "/auth/identity",
        data={"csrf_token": get_csrf_token(page), "role": "platform_admin"},
        follow_redirects=True,
    )
    page = client.get("/auth/login").get_data(as_text=True)
    client.post(
        "/auth/login",
        data={
            "csrf_token": get_csrf_token(page),
            "identifier": "must-change",
            "password": "initial1",
        },
        follow_redirects=True,
    )

    blocked = client.get("/admin", follow_redirects=False)
    assert blocked.status_code == 302
    assert blocked.headers["Location"].startswith("/me/password")

    password_page = client.get(blocked.headers["Location"]).get_data(as_text=True)
    assert "change-password-form" in password_page
    response = client.post(
        "/me/password",
        data={
            "csrf_token": get_csrf_token(password_page),
            "current_password": "initial1",
            "new_password": "changed1",
            "new_password_confirm": "changed1",
        },
        follow_redirects=False,
    )
    assert response.status_code == 302
    assert "/auth/" in response.headers["Location"]

    page = client.get("/auth/identity").get_data(as_text=True)
    client.post(
        "/auth/identity",
        data={"csrf_token": get_csrf_token(page), "role": "platform_admin"},
        follow_redirects=True,
    )
    page = client.get("/auth/login").get_data(as_text=True)
    client.post(
        "/auth/login",
        data={
            "csrf_token": get_csrf_token(page),
            "identifier": "must-change",
            "password": "changed1",
        },
        follow_redirects=True,
    )
    assert client.get("/admin").status_code == 200

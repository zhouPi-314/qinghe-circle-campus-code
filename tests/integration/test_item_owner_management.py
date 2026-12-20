"""物品所有者的查看、编辑和上下架页面闭环。"""

from __future__ import annotations

import pytest

from app import db
from app.models.item import Item
from tests.fixtures.helpers import (
    create_campus,
    create_category,
    create_item,
    create_student_user,
    create_university,
)
from tests.integration.test_register_and_login import (
    choose_campus,
    choose_student_identity,
    get_csrf_token,
)

pytestmark = pytest.mark.integration


@pytest.fixture
def item_world(app):
    with app.app_context():
        university = create_university(code="ITEM-OWNER", name="物品管理测试大学")
        campus = create_campus(university, code="MAIN", name="主校区")
        category = create_category(slug="owner-books", name="教材")
        owner = create_student_user(
            university,
            campus,
            student_no="OWNER001",
            password="ownerpass1",
            nickname="物品所有者",
        )
        item = create_item(
            owner, category.id, campus.id, title="原物品名称", mode="give"
        )
        yield {
            "university_id": university.id,
            "campus_id": campus.id,
            "category_id": category.id,
            "item_id": item.id,
        }


def login_created_student(client, world, *, student_no: str, password: str):
    choose_student_identity(client)
    choose_campus(client, world["university_id"], world["campus_id"])
    page = client.get("/auth/login").get_data(as_text=True)
    response = client.post(
        "/auth/login",
        data={
            "csrf_token": get_csrf_token(page),
            "identifier": student_no,
            "password": password,
        },
        follow_redirects=True,
    )
    assert response.status_code == 200


def test_owner_sees_item_in_my_items_page(client, item_world):
    login_created_student(
        client, item_world, student_no="OWNER001", password="ownerpass1"
    )
    response = client.get("/me/items")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert "我的物品" in html
    assert "原物品名称" in html
    assert "编辑" in html
    assert "下架" in html


def test_owner_edits_item_through_route(client, app, item_world):
    login_created_student(
        client, item_world, student_no="OWNER001", password="ownerpass1"
    )
    page = client.get(f"/items/{item_world['item_id']}/edit").get_data(as_text=True)
    response = client.post(
        f"/items/{item_world['item_id']}/edit",
        data={
            "csrf_token": get_csrf_token(page),
            "title": "修改后的教材名称",
            "description": "仅用于本地集成测试的物品描述",
            "condition": "good",
            "category_id": item_world["category_id"],
            "campus_id": item_world["campus_id"],
            "mode": "give",
            "sale_price": "",
        },
        follow_redirects=False,
    )
    assert response.status_code == 302
    with app.app_context():
        item = db.session.get(Item, item_world["item_id"])
        assert item.title == "修改后的教材名称"
        assert item.mode == "give"


def test_owner_off_shelves_and_relists_item(client, app, item_world):
    login_created_student(
        client, item_world, student_no="OWNER001", password="ownerpass1"
    )
    page = client.get("/me/items").get_data(as_text=True)
    response = client.post(
        f"/items/{item_world['item_id']}/shelf",
        data={"csrf_token": get_csrf_token(page), "action": "off_shelf"},
        follow_redirects=False,
    )
    assert response.status_code == 302
    with app.app_context():
        assert db.session.get(Item, item_world["item_id"]).status == "off_shelf"

    page = client.get("/me/items").get_data(as_text=True)
    response = client.post(
        f"/items/{item_world['item_id']}/shelf",
        data={"csrf_token": get_csrf_token(page), "action": "relist"},
        follow_redirects=False,
    )
    assert response.status_code == 302
    with app.app_context():
        assert db.session.get(Item, item_world["item_id"]).status == "active"


def test_other_student_cannot_open_edit_form(client, app, item_world):
    with app.app_context():
        university_id = item_world["university_id"]
        campus_id = item_world["campus_id"]
        from app.models.university import Campus, University

        create_student_user(
            db.session.get(University, university_id),
            db.session.get(Campus, campus_id),
            student_no="OTHER001",
            phone="13900002222",
            password="otherpass1",
        )
    login_created_student(
        client, item_world, student_no="OTHER001", password="otherpass1"
    )
    response = client.get(
        f"/items/{item_world['item_id']}/edit", follow_redirects=False
    )
    assert response.status_code == 403

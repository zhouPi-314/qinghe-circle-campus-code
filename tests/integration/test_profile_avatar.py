"""头像上传、替换、移除与个人资料展示。"""

from __future__ import annotations

from io import BytesIO

import pytest
from PIL import Image

from app import db
from app.core.errors import InputError
from app.core.storage import FakeStorage
from app.models.user import User
from app.services import profile_service
from tests.fixtures.helpers import (
    create_campus,
    create_student_user,
    create_university,
)

pytestmark = pytest.mark.integration


def _image(color: str, size: tuple[int, int] = (96, 96), fmt: str = "PNG") -> bytes:
    buffer = BytesIO()
    Image.new("RGB", size, color).save(buffer, format=fmt)
    return buffer.getvalue()


def test_avatar_replace_removes_old_object_and_remove_clears_key(app, monkeypatch):
    storage = FakeStorage()
    monkeypatch.setattr(profile_service, "storage_from_config", lambda _config: storage)
    with app.app_context():
        university = create_university()
        campus = create_campus(university)
        user = create_student_user(university, campus, nickname="完整姓名测试生")

        first = _image("green")
        profile_service.update_avatar(user, content=first, content_type="image/png")
        db.session.expire_all()
        saved = db.session.get(User, user.id)
        first_key = saved.avatar_object_key
        assert first_key.startswith("fake/avatars/")
        assert saved.nickname == "完整姓名测试生"
        with Image.open(BytesIO(storage.objects[first_key])) as stored_first:
            assert stored_first.size == (96, 96)
            assert stored_first.getpixel((0, 0)) == (0, 128, 0)

        second = _image("blue")
        profile_service.update_avatar(saved, content=second, content_type="image/png")
        db.session.expire_all()
        saved = db.session.get(User, user.id)
        second_key = saved.avatar_object_key
        assert second_key != first_key
        assert first_key not in storage.objects
        with Image.open(BytesIO(storage.objects[second_key])) as stored_second:
            assert stored_second.getpixel((0, 0)) == (0, 0, 255)

        profile_service.remove_avatar(saved)
        db.session.expire_all()
        assert db.session.get(User, user.id).avatar_object_key is None
        assert second_key not in storage.objects


@pytest.mark.parametrize(
    ("content", "content_type"),
    [
        (b"not an image", "image/png"),
        (_image("green", fmt="GIF"), "image/png"),
        (_image("green", size=(16, 16)), "image/png"),
        (b"\x89PNG\r\n\x1a\n" + b"0" * (2 * 1024 * 1024), "image/png"),
    ],
    ids=["forged", "wrong-format", "small", "oversize"],
)
def test_avatar_rejects_invalid_format_dimensions_or_size(content, content_type):
    with pytest.raises(InputError):
        profile_service.validate_avatar(content, content_type)


def test_profile_page_uses_full_student_name(app, client):
    with app.app_context():
        university = create_university()
        campus = create_campus(university)
        user = create_student_user(university, campus, nickname="测试全名同学")
        user_id = user.id
    with client.session_transaction() as session:
        session["auth.user_id"] = user_id
    response = client.get("/me/profile")
    html = response.get_data(as_text=True)
    assert response.status_code == 200
    assert "测试全名同学" in html
    assert "上传头像" in html
    assert "不超过 2 MB" in html


def test_avatar_reencoding_strips_exif_metadata():
    buffer = BytesIO()
    image = Image.new("RGB", (96, 96), "green")
    exif = Image.Exif()
    exif[0x010F] = "Sensitive Camera Identifier"
    image.save(buffer, format="JPEG", exif=exif)
    normalized = profile_service.normalize_avatar(buffer.getvalue(), "image/jpeg")
    with Image.open(BytesIO(normalized)) as result:
        assert len(result.getexif()) == 0
        assert result.format == "JPEG"

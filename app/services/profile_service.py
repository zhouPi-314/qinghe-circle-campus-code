"""个人头像服务：内容校验、R2 写入、替换与删除。"""

from __future__ import annotations

from datetime import UTC, datetime
from io import BytesIO

from flask import current_app
from PIL import Image, UnidentifiedImageError
from sqlalchemy import select

from app import db
from app.core.errors import InputError, NotFoundError
from app.core.storage import StorageError, storage_from_config
from app.models.user import User

MAX_AVATAR_BYTES = 2 * 1024 * 1024
MAX_AVATAR_EDGE = 4096
MIN_AVATAR_EDGE = 32
_FORMAT_BY_CONTENT_TYPE = {
    "image/jpeg": "JPEG",
    "image/png": "PNG",
    "image/webp": "WEBP",
}


def validate_avatar(content: bytes, content_type: str) -> None:
    """校验头像；实际保存时会重新编码以移除 EXIF 等元数据。"""
    normalize_avatar(content, content_type)


def normalize_avatar(content: bytes, content_type: str) -> bytes:
    """实际解码后按原格式重新编码，移除 EXIF、GPS 和附加文件段。"""
    expected_format = _FORMAT_BY_CONTENT_TYPE.get(content_type)
    if expected_format is None:
        raise InputError("头像只允许 JPEG、PNG 或 WebP 格式。")
    if not content:
        raise InputError("请选择头像文件。")
    if len(content) > MAX_AVATAR_BYTES:
        raise InputError("头像不能超过 2 MB。")
    try:
        with Image.open(BytesIO(content)) as image:
            if image.format != expected_format:
                raise InputError("头像文件内容与声明格式不一致。")
            width, height = image.size
            if (
                width < MIN_AVATAR_EDGE
                or height < MIN_AVATAR_EDGE
                or width > MAX_AVATAR_EDGE
                or height > MAX_AVATAR_EDGE
            ):
                raise InputError("头像尺寸需在 32×32 到 4096×4096 像素之间。")
            image.verify()
        with Image.open(BytesIO(content)) as image:
            image.load()
            normalized = _reencode_avatar(image, expected_format)
    except InputError:
        raise
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        raise InputError("文件内容不是可读取的有效图片。") from None
    if len(normalized) > MAX_AVATAR_BYTES:
        raise InputError("头像处理后的文件超过 2 MB，请换一张更小的图片。")
    return normalized


def update_avatar(actor, *, content: bytes, content_type: str) -> None:
    """保存新头像，数据库提交后再清理旧对象，避免数据库引用悬空。"""
    content = normalize_avatar(content, content_type)
    user = _locked_user(actor.id)
    storage = _storage()
    old_key = user.avatar_object_key
    try:
        new_key = storage.put_image(content, content_type, namespace="avatars")
    except StorageError as err:
        raise InputError(str(err)) from None

    user.avatar_object_key = new_key
    user.updated_at = datetime.now(UTC)
    try:
        db.session.commit()
    except Exception:
        db.session.rollback()
        _delete_new_object_best_effort(storage, new_key)
        raise
    if old_key and old_key != new_key:
        _delete_old_object_best_effort(storage, old_key)


def _reencode_avatar(image: Image.Image, expected_format: str) -> bytes:
    output = BytesIO()
    has_alpha = "A" in image.getbands() or "transparency" in image.info
    if expected_format == "JPEG":
        image.convert("RGB").save(output, format="JPEG", quality=88, optimize=True)
    elif expected_format == "PNG":
        image.convert("RGBA" if has_alpha else "RGB").save(
            output, format="PNG", optimize=True
        )
    else:
        image.convert("RGBA" if has_alpha else "RGB").save(
            output, format="WEBP", quality=88, method=4
        )
    return output.getvalue()


def remove_avatar(actor) -> None:
    """移除当前头像；先解除数据库引用，再清理对象存储。"""
    user = _locked_user(actor.id)
    old_key = user.avatar_object_key
    if not old_key:
        return
    user.avatar_object_key = None
    user.updated_at = datetime.now(UTC)
    db.session.commit()
    try:
        storage = storage_from_config(current_app.config["APP_CONFIG"])
    except StorageError:
        current_app.logger.warning(
            "头像数据库引用已移除，但对象存储未配置，旧对象未清理；key=%s", old_key
        )
        return
    _delete_old_object_best_effort(storage, old_key)


def _locked_user(user_id: int) -> User:
    user = db.session.scalar(select(User).where(User.id == user_id).with_for_update())
    if user is None or user.status != "active":
        raise NotFoundError("当前账号不可用。")
    return user


def _storage():
    try:
        return storage_from_config(current_app.config["APP_CONFIG"])
    except StorageError as err:
        raise InputError(str(err)) from None


def _delete_old_object_best_effort(storage, object_key: str) -> None:
    try:
        storage.delete_image(object_key)
    except Exception:
        current_app.logger.warning(
            "头像数据库已更新，但旧对象清理失败；key=%s", object_key
        )


def _delete_new_object_best_effort(storage, object_key: str) -> None:
    try:
        storage.delete_image(object_key)
    except Exception:
        current_app.logger.warning(
            "头像数据库提交失败，新对象清理未成功；key=%s", object_key
        )

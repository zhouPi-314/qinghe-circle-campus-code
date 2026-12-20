"""三校合成账号重建脚本：停用旧演示校、事务写入与幂等性。"""

from __future__ import annotations

import pytest
from sqlalchemy import func, select

from app import db
from app.models.university import StudentRegistryRecord, University
from app.models.user import User
from app.services import directory_service
from tests.fixtures.helpers import (
    create_campus,
    create_platform_admin,
    create_student_user,
    create_university,
)
from tools import rebuild_school_demo as rebuilder

pytestmark = pytest.mark.integration

_CODES = ("510101", "510102", "510103")


def _manifest():
    schools = []
    for index, code in enumerate(_CODES):
        prefix = f"school{index}"
        schools.append(
            {
                "university_code": code,
                "station_name": f"[课程演示]{index}号服务站",
                "accounts": [
                    {
                        "kind": "university_admin",
                        "login_name": f"demo_{prefix}_university_admin",
                        "nickname": f"{index}号校级测试管理员",
                        "password": "DemoPass123456",
                    },
                    {
                        "kind": "station_manager",
                        "login_name": f"demo_{prefix}_station_manager",
                        "nickname": f"{index}号站点测试管理员",
                        "password": "DemoPass123456",
                    },
                    {
                        "kind": "student",
                        "student_no": f"QHDEMO2617SCHOOL{index}",
                        "login_name": None,
                        "nickname": f"{index}号合成测试生",
                        "phone": f"1000000000{index}",
                        "campus_code": "MAIN",
                        "grade": "2026级",
                        "class_name": "课程测试班",
                        "college": "计算机学院",
                        "major": "软件工程",
                        "password": "DemoPass123456",
                    },
                ],
            }
        )
    return {
        "version": 1,
        "managed_prefix": "demo_",
        "legacy_demo_university_code": "QHDEMO2026",
        "platform_admin": {
            "login_name": "demo_platform_admin",
            "nickname": "课程演示平台管理员",
            "password": "DemoPass123456",
        },
        "schools": schools,
    }


def test_rebuild_disables_legacy_and_is_idempotent(app):
    manifest = _manifest()
    with app.app_context():
        old = create_university(code="QHDEMO2026", name="旧虚构演示大学")
        old_campus = create_campus(old)
        old_user = create_student_user(
            old, old_campus, student_no="OLD1", phone="13900009111"
        )
        admin, _ = create_platform_admin()
        rows = ["university_code,college_code,college_name,major_code,major_name"]
        for index, code in enumerate(_CODES):
            university = create_university(code=code, name=f"{index}号测试大学")
            create_campus(university)
            rows.append(f"{code},CS,计算机学院,CS-01,软件工程")
        directory_service.sync_directory(
            admin,
            csv_bytes=("\n".join(rows) + "\n").encode(),
            catalog_version="test-v1",
        )

        universities, campuses = rebuilder._validate_targets(manifest)
        rebuilder._check_account_ownership(manifest)
        first = rebuilder._apply(manifest, universities, campuses)
        assert first["legacy_users_disabled"] == 1
        assert first["registry_rows"] == 3
        db.session.expire_all()
        assert db.session.get(University, old.id).status == "inactive"
        assert db.session.get(User, old_user.id).status == "disabled"
        assert (
            db.session.scalar(
                select(func.count())
                .select_from(User)
                .where(User.login_name.like("demo_%"))
            )
            == 7
        )
        assert (
            db.session.scalar(
                select(func.count())
                .select_from(StudentRegistryRecord)
                .where(StudentRegistryRecord.college_id.is_not(None))
            )
            == 3
        )

        second = rebuilder._apply(manifest, universities, campuses)
        assert second["created_accounts"] == 0
        assert second["updated_accounts"] == 10
        assert second["registry_rows"] == 3
        assert (
            db.session.scalar(
                select(func.count())
                .select_from(User)
                .where(User.login_name.like("demo_%"))
            )
            == 7
        )

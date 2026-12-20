"""学院专业目录同步、名单校验与学生展示。"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app import db
from app.core.errors import InputError, PermissionDeniedError
from app.core.permissions import to_current_user
from app.models.university import AcademicCollege, AcademicMajor, StudentRegistryRecord
from app.services import auth_service, directory_service
from tests.fixtures.helpers import (
    create_campus,
    create_platform_admin,
    create_student_user,
    create_university,
)

pytestmark = pytest.mark.integration


def _catalog_csv() -> bytes:
    return (
        "university_code,college_code,college_name,major_code,major_name\n"
        "510001,CS,计算机学院,CS-01,软件工程\n"
        "510001,CS,计算机学院,CS-02,计算机科学与技术\n"
        "510001,BIZ,商学院,BIZ-01,工商管理\n"
    ).encode()


def test_sync_validates_import_and_displays_catalog_names(app):
    with app.app_context():
        university = create_university()
        campus = create_campus(university)
        admin, _ = create_platform_admin()

        result = directory_service.sync_directory(
            admin, csv_bytes=_catalog_csv(), catalog_version="test-v1"
        )
        assert result == {"rows": 3, "colleges": 2, "majors": 3}
        assert len(directory_service.list_colleges(university.id)) == 2
        software = next(
            major
            for major in directory_service.list_majors(university.id)
            if major.name == "软件工程"
        )

        valid_csv = (
            "学号,姓名,手机号,校区代码,年级,班级,专业,学院\n"
            "2026001,目录测试生,13800006101,MAIN,2026级,软工1班,软件工程,计算机学院\n"
        ).encode("utf-8-sig")
        batch = auth_service.import_students(
            to_current_user(admin),
            university_id=university.id,
            csv_bytes=valid_csv,
        )
        assert batch.success_rows == 1 and batch.failed_rows == 0
        record = db.session.scalar(
            select(StudentRegistryRecord).where(
                StudentRegistryRecord.student_no == "2026001"
            )
        )
        assert record.college_id is not None
        assert record.major_id == software.id

        user = create_student_user(
            university, campus, student_no="2026001", nickname=record.full_name
        )
        record.registered_user_id = user.id
        db.session.commit()
        placement = directory_service.student_placement(user.id)
        assert placement.college_name == "计算机学院"
        assert placement.major_name == "软件工程"


def test_import_rejects_major_from_another_college(app):
    with app.app_context():
        university = create_university()
        create_campus(university)
        admin, _ = create_platform_admin()
        directory_service.sync_directory(
            admin, csv_bytes=_catalog_csv(), catalog_version="test-v1"
        )
        invalid_csv = (
            "学号,姓名,手机号,校区代码,年级,班级,专业,学院\n"
            "2026002,错配测试生,13800006102,MAIN,2026级,测试班,工商管理,计算机学院\n"
        ).encode()
        batch = auth_service.import_students(
            to_current_user(admin),
            university_id=university.id,
            csv_bytes=invalid_csv,
        )
        assert batch.success_rows == 0
        assert batch.failed_rows == 1
        assert "不属于" in batch.error_summary[0]["reason"]
        assert (
            db.session.scalar(
                select(StudentRegistryRecord).where(
                    StudentRegistryRecord.student_no == "2026002"
                )
            )
            is None
        )


def test_directory_sync_is_platform_admin_only_and_atomic(app):
    with app.app_context():
        university = create_university()
        create_campus(university)
        admin, _ = create_platform_admin()
        bad = (
            "university_code,college_code,college_name,major_code,major_name\n"
            "510001,CS,计算机学院,CS-01,软件工程\n"
            "999999,XX,不存在学院,XX-01,不存在专业\n"
        ).encode()
        with pytest.raises(InputError):
            directory_service.sync_directory(admin, csv_bytes=bad, catalog_version="bad")
        assert db.session.scalar(select(AcademicCollege.id)) is None
        assert db.session.scalar(select(AcademicMajor.id)) is None
        with pytest.raises(PermissionDeniedError):
            directory_service.sync_directory(
                object(), csv_bytes=_catalog_csv(), catalog_version="bad"
            )


@pytest.mark.parametrize(
    "bad_row",
    [
        "510001,CS,计算机学院,CS-01," + "专" * 129,
        "510001," + "C" * 33 + ",计算机学院,CS-01,软件工程",
        "510001,CS,计算机\n学院,CS-01,软件工程",
    ],
    ids=["name-too-long", "code-too-long", "control-character"],
)
def test_directory_sync_rejects_invalid_field_before_database_write(app, bad_row):
    with app.app_context():
        create_university()
        admin, _ = create_platform_admin()
        csv_bytes = (
            "university_code,college_code,college_name,major_code,major_name\n"
            + bad_row
            + "\n"
        ).encode()
        with pytest.raises(InputError):
            directory_service.sync_directory(
                admin, csv_bytes=csv_bytes, catalog_version="bad"
            )
        assert db.session.scalar(select(AcademicCollege.id)) is None
        assert db.session.scalar(select(AcademicMajor.id)) is None


def test_directory_sync_rejects_duplicate_major_name_in_same_college(app):
    with app.app_context():
        create_university()
        admin, _ = create_platform_admin()
        csv_bytes = (
            "university_code,college_code,college_name,major_code,major_name\n"
            "510001,CS,计算机学院,CS-01,软件工程\n"
            "510001,CS,计算机学院,CS-02,软件工程\n"
        ).encode()
        with pytest.raises(InputError, match="专业名称"):
            directory_service.sync_directory(
                admin, csv_bytes=csv_bytes, catalog_version="bad"
            )
        assert db.session.scalar(select(AcademicCollege.id)) is None
        assert db.session.scalar(select(AcademicMajor.id)) is None

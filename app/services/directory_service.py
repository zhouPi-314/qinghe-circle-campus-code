"""三校学院与专业目录：索引、同步、校验和学生展示。

目录按学校隔离。已经启用目录的学校必须通过“学院 + 所属专业”校验；尚未
装载目录的历史学校可以继续读取旧名单，便于添加式迁移，但新学校上线前
必须先执行目录种子同步。
"""

from __future__ import annotations

import csv
import io
import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select

from app import db
from app.core.errors import InputError, PermissionDeniedError
from app.models.university import (
    AcademicCollege,
    AcademicMajor,
    StudentRegistryRecord,
    University,
)

_HEADERS = (
    "university_code",
    "college_code",
    "college_name",
    "major_code",
    "major_name",
)


def normalize_catalog_name(value: str | None) -> str:
    """统一全半角与连续空白，不用模糊匹配替代目录主数据。"""
    normalized = unicodedata.normalize("NFKC", value or "")
    return " ".join(normalized.split())


@dataclass(frozen=True)
class Placement:
    college_id: int | None
    major_id: int | None
    college_name: str
    major_name: str


@dataclass(frozen=True)
class CatalogLookup:
    configured: bool
    colleges_by_name: dict[str, AcademicCollege]
    majors_by_name: dict[tuple[int, str], AcademicMajor]

    def resolve(self, *, college: str, major: str) -> Placement:
        college_name = normalize_catalog_name(college)
        major_name = normalize_catalog_name(major)
        if not self.configured:
            return Placement(None, None, college_name, major_name)
        selected_college = self.colleges_by_name.get(college_name)
        if selected_college is None:
            raise InputError(
                f"学院“{college_name}”不在本校目录中。",
                field_errors={"college": "请使用本校学院目录中的名称。"},
            )
        selected_major = self.majors_by_name.get((selected_college.id, major_name))
        if selected_major is None:
            raise InputError(
                f"专业“{major_name}”不属于“{selected_college.name}”或不在本校目录中。",
                field_errors={"major": "请选择该学院下属专业。"},
            )
        return Placement(
            selected_college.id,
            selected_major.id,
            selected_college.name,
            selected_major.name,
        )


def build_catalog_lookup(university_id: int) -> CatalogLookup:
    colleges = list(
        db.session.scalars(
            select(AcademicCollege)
            .where(
                AcademicCollege.university_id == university_id,
                AcademicCollege.status == "active",
            )
            .order_by(AcademicCollege.name)
        ).all()
    )
    majors = list(
        db.session.scalars(
            select(AcademicMajor)
            .where(
                AcademicMajor.university_id == university_id,
                AcademicMajor.status == "active",
            )
            .order_by(AcademicMajor.name)
        ).all()
    )
    return CatalogLookup(
        configured=bool(colleges or majors),
        colleges_by_name={college.name: college for college in colleges},
        majors_by_name={(major.college_id, major.name): major for major in majors},
    )


def list_colleges(university_id: int) -> list[AcademicCollege]:
    return list(
        db.session.scalars(
            select(AcademicCollege)
            .where(
                AcademicCollege.university_id == university_id,
                AcademicCollege.status == "active",
            )
            .order_by(AcademicCollege.name)
        ).all()
    )


def list_majors(university_id: int, *, college_id: int | None = None) -> list[AcademicMajor]:
    stmt = select(AcademicMajor).where(
        AcademicMajor.university_id == university_id,
        AcademicMajor.status == "active",
    )
    if college_id is not None:
        stmt = stmt.where(AcademicMajor.college_id == college_id)
    return list(db.session.scalars(stmt.order_by(AcademicMajor.name)).all())


def student_placement(user_id: int) -> Placement | None:
    """返回目录中的现行名称；旧名单未关联目录时回退到名单快照。"""
    record = db.session.scalar(
        select(StudentRegistryRecord).where(StudentRegistryRecord.registered_user_id == user_id)
    )
    if record is None:
        return None
    if record.college_id is None or record.major_id is None:
        return Placement(None, None, record.college, record.major)
    college = db.session.get(AcademicCollege, record.college_id)
    major = db.session.get(AcademicMajor, record.major_id)
    if (
        college is None
        or major is None
        or college.university_id != record.university_id
        or major.university_id != record.university_id
        or major.college_id != college.id
    ):
        return Placement(None, None, record.college, record.major)
    return Placement(college.id, major.id, college.name, major.name)


def sync_directory(actor, *, csv_bytes: bytes, catalog_version: str) -> dict[str, int]:
    """由平台管理员整批同步目录；先完整校验，再在同一事务中写入。"""
    if getattr(actor, "role", None) != "platform_admin":
        raise PermissionDeniedError("只有平台管理员可以同步学院与专业目录。")
    version = catalog_version.strip()
    if not version or len(version) > 32:
        raise InputError("目录版本必须为 1 到 32 个字符。")
    try:
        text = csv_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise InputError("目录文件必须是 UTF-8 编码。") from None
    reader = csv.DictReader(io.StringIO(text))
    if reader.fieldnames is None or any(header not in reader.fieldnames for header in _HEADERS):
        raise InputError("目录表头应为：" + ",".join(_HEADERS))

    rows: list[dict[str, str]] = []
    university_codes: set[str] = set()
    college_codes: dict[tuple[str, str], str] = {}
    college_names: dict[tuple[str, str], str] = {}
    major_keys: set[tuple[str, str]] = set()
    major_names: dict[tuple[str, str, str], str] = {}
    for row_no, raw in enumerate(reader, start=2):
        row = {key: (raw.get(key) or "").strip() for key in _HEADERS}
        if not all(row.values()):
            raise InputError(f"目录第 {row_no} 行存在空字段。")
        for key in ("university_code", "college_code", "major_code"):
            _validate_catalog_text(row_no, key, row[key], max_length=32)
        for key in ("college_name", "major_name"):
            _validate_catalog_text(row_no, key, row[key], max_length=128)
        for name_key in ("college_name", "major_name"):
            row[name_key] = normalize_catalog_name(row[name_key])
        university_code = row["university_code"]
        college_key = (university_code, row["college_code"])
        college_name_key = (university_code, row["college_name"])
        major_key = (university_code, row["major_code"])
        if (
            college_key in college_codes
            and college_codes[college_key] != row["college_name"]
        ):
            raise InputError(f"目录第 {row_no} 行的学院代码对应了不同名称。")
        if (
            college_name_key in college_names
            and college_names[college_name_key] != row["college_code"]
        ):
            raise InputError(f"目录第 {row_no} 行的学院名称对应了不同代码。")
        if major_key in major_keys:
            raise InputError(f"目录第 {row_no} 行的专业代码重复：{row['major_code']}。")
        major_name_key = (
            university_code,
            row["college_code"],
            row["major_name"],
        )
        if (
            major_name_key in major_names
            and major_names[major_name_key] != row["major_code"]
        ):
            raise InputError(
                f"目录第 {row_no} 行在同一学院内重复使用专业名称：{row['major_name']}。"
            )
        university_codes.add(university_code)
        college_codes[college_key] = row["college_name"]
        college_names[college_name_key] = row["college_code"]
        major_keys.add(major_key)
        major_names[major_name_key] = row["major_code"]
        rows.append(row)
    if not rows:
        raise InputError("目录文件没有数据行。")

    universities = {
        university.code: university
        for university in db.session.scalars(
            select(University).where(University.code.in_(university_codes))
        ).all()
    }
    missing = sorted(code for code in university_codes if code not in universities)
    if missing:
        raise InputError("目录引用了不存在的高校代码：" + "、".join(missing))

    now = datetime.now(UTC)
    college_cache: dict[tuple[int, str], AcademicCollege] = {}
    major_cache: dict[tuple[int, str], AcademicMajor] = {}
    for row in rows:
        university = universities[row["university_code"]]
        college_key = (university.id, row["college_code"])
        college = college_cache.get(college_key)
        if college is None:
            college = db.session.scalar(
                select(AcademicCollege).where(
                    AcademicCollege.university_id == university.id,
                    AcademicCollege.code == row["college_code"],
                )
            )
            if college is None:
                college = AcademicCollege(
                    university_id=university.id,
                    code=row["college_code"],
                    name=row["college_name"],
                    catalog_version=version,
                    status="active",
                    created_at=now,
                    updated_at=now,
                )
                db.session.add(college)
                db.session.flush()
            else:
                _update_catalog_row(
                    college,
                    name=row["college_name"],
                    version=version,
                    now=now,
                )
            college_cache[college_key] = college
        elif normalize_catalog_name(college.name) != normalize_catalog_name(row["college_name"]):
            raise InputError(
                f"学院代码 {row['college_code']} 在目录中对应了不同名称。"
            )

        major_key = (university.id, row["major_code"])
        major = major_cache.get(major_key) or db.session.scalar(
            select(AcademicMajor).where(
                AcademicMajor.university_id == university.id,
                AcademicMajor.code == row["major_code"],
            )
        )
        if major is None:
            major = AcademicMajor(
                university_id=university.id,
                college_id=college.id,
                code=row["major_code"],
                name=row["major_name"],
                catalog_version=version,
                status="active",
                created_at=now,
                updated_at=now,
            )
            db.session.add(major)
        elif major.college_id != college.id:
            raise InputError(
                f"专业代码 {row['major_code']} 已属于其他学院，不能在本批次中改挂。"
            )
        else:
            _update_catalog_row(
                major,
                name=row["major_name"],
                version=version,
                now=now,
            )
        major_cache[major_key] = major
    db.session.commit()
    return {
        "rows": len(rows),
        "colleges": len(college_cache),
        "majors": len(major_cache),
    }


def _update_catalog_row(row, *, name: str, version: str, now: datetime) -> None:
    row.name = name
    row.catalog_version = version
    row.status = "active"
    row.updated_at = now


def _validate_catalog_text(
    row_no: int, field: str, value: str, *, max_length: int
) -> None:
    if len(value) > max_length:
        raise InputError(f"目录第 {row_no} 行的 {field} 超过 {max_length} 个字符。")
    if any(ord(char) < 32 for char in value):
        raise InputError(f"目录第 {row_no} 行的 {field} 包含不支持的控制字符。")

"""停用旧虚构演示校，并重建三校合成测试账号。

默认只做只读预检。真正写入必须同时提供 --apply 和固定确认词。操作不删除
历史行，只停用旧演示校账号/组织并更新合成账号；整个写入在一个事务内完成。
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, date, datetime
from pathlib import Path

from sqlalchemy import select

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from app import create_app, db  # noqa: E402
from app.core.auth import normalize_phone, phone_hash  # noqa: E402
from app.core.errors import AppError  # noqa: E402
from app.models.item import Item  # noqa: E402
from app.models.university import (  # noqa: E402
    Campus,
    Station,
    StationManagerAssignment,
    StudentImportBatch,
    StudentRegistryRecord,
    University,
)
from app.models.user import User  # noqa: E402
from app.services import directory_service  # noqa: E402
from app.services.auth_service import hash_password  # noqa: E402
from app.services.notification_service import record_audit  # noqa: E402

CONFIRMATION = "REBUILD-QHDEMO-V2"


def _validate_manifest(manifest: dict) -> None:
    if manifest.get("version") != 1:
        raise AppError("演示清单版本不受支持。")
    if manifest.get("managed_prefix") != "demo_":
        raise AppError("清单 managed_prefix 必须为 demo_。")
    if len(manifest.get("schools", [])) != 3:
        raise AppError("清单必须恰好包含三所学校。")
    if not manifest.get("platform_admin", {}).get("login_name", "").startswith("demo_"):
        raise AppError("平台测试账号必须使用 demo_ 前缀。")


def _validate_targets(manifest: dict) -> tuple[dict[str, University], dict[str, Campus]]:
    universities: dict[str, University] = {}
    campuses: dict[str, Campus] = {}
    for school in manifest["schools"]:
        code = school["university_code"]
        university = db.session.scalar(
            select(University).where(University.code == code, University.status == "active")
        )
        if university is None:
            raise AppError(f"高校 {code} 尚未装载或已停用；请先执行高校种子。")
        catalog = directory_service.build_catalog_lookup(university.id)
        if not catalog.configured:
            raise AppError(f"高校 {code} 尚未装载学院专业目录。")
        universities[code] = university
        for account in school["accounts"]:
            if account["kind"] == "student":
                placement = catalog.resolve(
                    college=account["college"], major=account["major"]
                )
                if placement.college_id is None:
                    raise AppError("学生名单未能匹配学院专业目录。")
                campus = db.session.scalar(
                    select(Campus).where(
                        Campus.university_id == university.id,
                        Campus.code == account["campus_code"],
                        Campus.status == "active",
                    )
                )
                if campus is None:
                    raise AppError(f"高校 {code} 缺少校区 {account['campus_code']}。")
                campuses[account["student_no"]] = campus
    return universities, campuses


def _check_account_ownership(manifest: dict) -> dict[str, int]:
    logins = [manifest["platform_admin"]["login_name"]]
    student_nos: list[tuple[str, str, str | None]] = []
    station_logins: set[str] = set()
    for school in manifest["schools"]:
        for account in school["accounts"]:
            if account["kind"] == "student":
                student_nos.append(
                    (school["university_code"], account["student_no"], account.get("login_name"))
                )
            else:
                logins.append(account["login_name"])
                if account["kind"] == "station_manager":
                    station_logins.add(account["login_name"])
    for login_name in logins:
        if not login_name.startswith("demo_"):
            raise AppError("所有测试登录名必须使用 demo_ 前缀。")
        existing = db.session.scalar(select(User).where(User.login_name == login_name))
        if existing is not None and not existing.login_name.startswith("demo_"):
            raise AppError("测试登录名与非演示账号冲突，已中止。")
    for university_code, student_no, _ in student_nos:
        university = db.session.scalar(select(University).where(University.code == university_code))
        existing = db.session.scalar(
            select(User).where(
                User.university_id == university.id, User.student_no == student_no
            )
        )
        if existing is not None and existing.nickname and "测试生" not in existing.nickname:
            raise AppError("测试学号与既有学生冲突，已中止。")
    return {
        "login_accounts": len(logins),
        "student_accounts": len(student_nos),
        "station_managers": len(station_logins),
    }


def _apply(manifest: dict, universities: dict[str, University], campuses: dict[str, Campus]):
    now = datetime.now(UTC)
    counts = {
        "legacy_users_disabled": 0,
        "legacy_items_withdrawn": 0,
        "created_accounts": 0,
        "updated_accounts": 0,
        "registry_rows": 0,
    }
    legacy = db.session.scalar(
        select(University).where(
            University.code == manifest["legacy_demo_university_code"]
        )
    )
    if legacy is not None and legacy.status == "active":
        legacy.status = "inactive"
        legacy.updated_at = now
    if legacy is not None:
        legacy_users = list(
            db.session.scalars(
                select(User).where(
                    User.university_id == legacy.id, User.status == "active"
                )
            ).all()
        )
        for user in legacy_users:
            user.status = "disabled"
            user.updated_at = now
        counts["legacy_users_disabled"] = len(legacy_users)
        legacy_items = list(
            db.session.scalars(
                select(Item).where(
                    Item.university_id == legacy.id,
                    Item.status.in_(("active", "off_shelf")),
                )
            ).all()
        )
        for item in legacy_items:
            if item.status == "active":
                item.status = "off_shelf"
                item.updated_at = now
                counts["legacy_items_withdrawn"] += 1
        for campus in db.session.scalars(
            select(Campus).where(Campus.university_id == legacy.id)
        ).all():
            campus.status = "inactive"
            campus.updated_at = now
        for station in db.session.scalars(
            select(Station).where(Station.university_id == legacy.id)
        ).all():
            station.status = "inactive"
            station.updated_at = now

    platform = _upsert_login_account(
        manifest["platform_admin"],
        role="platform_admin",
        university=None,
        now=now,
        counts=counts,
    )
    db.session.flush()

    for school in manifest["schools"]:
        university = universities[school["university_code"]]
        station_manager = None
        station = db.session.scalar(
            select(Station).where(
                Station.university_id == university.id,
                Station.name == school["station_name"],
            )
        )
        campus = next(
            campuses[account["student_no"]]
            for account in school["accounts"]
            if account["kind"] == "student"
        )
        if station is None:
            station = Station(
                university_id=university.id,
                campus_id=campus.id,
                name=school["station_name"],
                station_type="mixed",
                address="课程演示地址（不用于真实线下交接）",
                service_hours="仅自动化与验收测试",
                status="active",
                created_at=now,
                updated_at=now,
            )
            db.session.add(station)
            db.session.flush()
        else:
            station.status = "active"
            station.updated_at = now

        for account in school["accounts"]:
            if account["kind"] != "student":
                user = _upsert_login_account(
                    account,
                    role=account["kind"],
                    university=university,
                    now=now,
                    counts=counts,
                )
                if account["kind"] == "station_manager":
                    station_manager = user
                continue
            user = _upsert_student_account(
                account,
                university=university,
                campus=campuses[account["student_no"]],
                now=now,
                counts=counts,
            )

        if station_manager is None:
            raise AppError("每所学校必须包含站点测试管理员。")
        assignment = db.session.scalar(
            select(StationManagerAssignment).where(
                StationManagerAssignment.station_id == station.id,
                StationManagerAssignment.user_id == station_manager.id,
                StationManagerAssignment.status == "active",
            )
        )
        if assignment is None:
            db.session.add(
                StationManagerAssignment(
                    university_id=university.id,
                    station_id=station.id,
                    user_id=station_manager.id,
                    started_on=date.today(),
                    status="active",
                    created_at=now,
                )
            )

        batch = StudentImportBatch(
            university_id=university.id,
            uploaded_by_user_id=platform.id,
            original_filename="synthetic-demo-roster.local.json",
            file_sha256="0" * 64,
            total_rows=sum(
                account["kind"] == "student" for account in school["accounts"]
            ),
            success_rows=sum(
                account["kind"] == "student" for account in school["accounts"]
            ),
            failed_rows=0,
            status="completed",
            error_summary=[],
            created_at=now,
            completed_at=now,
        )
        db.session.add(batch)
        db.session.flush()
        catalog = directory_service.build_catalog_lookup(university.id)
        for account in school["accounts"]:
            if account["kind"] != "student":
                continue
            user = db.session.scalar(
                select(User).where(
                    User.university_id == university.id,
                    User.student_no == account["student_no"],
                )
            )
            record = db.session.scalar(
                select(StudentRegistryRecord).where(
                    StudentRegistryRecord.university_id == university.id,
                    StudentRegistryRecord.student_no == account["student_no"],
                )
            )
            placement = catalog.resolve(
                college=account["college"], major=account["major"]
            )
            phone = normalize_phone(account["phone"])
            phone_digest = phone_hash(phone)
            if record is None:
                record = StudentRegistryRecord(
                    university_id=university.id,
                    campus_id=campuses[account["student_no"]].id,
                    latest_import_batch_id=batch.id,
                    student_no=account["student_no"],
                    full_name=account["nickname"],
                    phone_hash=phone_digest,
                    phone_last4=phone[-4:],
                    grade=account["grade"],
                    class_name=account["class_name"],
                    major=placement.major_name,
                    college=placement.college_name,
                    college_id=placement.college_id,
                    major_id=placement.major_id,
                    status="active",
                    registered_user_id=user.id,
                    created_at=now,
                    updated_at=now,
                )
                db.session.add(record)
            else:
                record.campus_id = campuses[account["student_no"]].id
                record.latest_import_batch_id = batch.id
                record.full_name = account["nickname"]
                record.phone_hash = phone_digest
                record.phone_last4 = phone[-4:]
                record.grade = account["grade"]
                record.class_name = account["class_name"]
                record.major = placement.major_name
                record.college = placement.college_name
                record.college_id = placement.college_id
                record.major_id = placement.major_id
                record.status = "active"
                record.registered_user_id = user.id
                record.updated_at = now
            counts["registry_rows"] += 1

    record_audit(
        actor_user_id=platform.id,
        university_id=None,
        action="operations.rebuild_school_demo",
        entity_type="university",
        entity_id=None,
        detail=counts,
    )
    db.session.commit()
    return counts


def _upsert_login_account(account, *, role, university, now, counts):
    user = db.session.scalar(select(User).where(User.login_name == account["login_name"]))
    if user is None:
        user = User(
            university_id=university.id if university else None,
            campus_id=None,
            login_name=account["login_name"],
            student_no=None,
            phone_hash=None,
            password_hash=hash_password(account["password"]),
            password_must_change=False,
            nickname=account["nickname"],
            avatar_object_key=None,
            role=role,
            status="active",
            created_at=now,
            updated_at=now,
        )
        db.session.add(user)
        counts["created_accounts"] += 1
    else:
        user.university_id = university.id if university else None
        user.password_hash = hash_password(account["password"])
        user.password_must_change = False
        user.nickname = account["nickname"]
        user.role = role
        user.status = "active"
        user.updated_at = now
        counts["updated_accounts"] += 1
    return user


def _upsert_student_account(account, *, university, campus, now, counts):
    user = db.session.scalar(
        select(User).where(
            User.university_id == university.id, User.student_no == account["student_no"]
        )
    )
    phone = normalize_phone(account["phone"])
    phone_digest = phone_hash(phone)
    if user is None:
        user = User(
            university_id=university.id,
            campus_id=campus.id,
            login_name=None,
            student_no=account["student_no"],
            phone_hash=phone_digest,
            password_hash=hash_password(account["password"]),
            password_must_change=False,
            nickname=account["nickname"],
            avatar_object_key=None,
            role="student",
            status="active",
            created_at=now,
            updated_at=now,
        )
        db.session.add(user)
        counts["created_accounts"] += 1
    else:
        user.campus_id = campus.id
        user.phone_hash = phone_digest
        user.password_hash = hash_password(account["password"])
        user.password_must_change = False
        user.nickname = account["nickname"]
        user.role = "student"
        user.status = "active"
        user.updated_at = now
        counts["updated_accounts"] += 1
    db.session.flush()
    return user


def main() -> int:
    parser = argparse.ArgumentParser(description="预检或重建三校合成测试数据")
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--confirm", default="")
    args = parser.parse_args()
    try:
        manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
        _validate_manifest(manifest)
    except (OSError, json.JSONDecodeError, AppError) as err:
        print(getattr(err, "message", str(err)), file=sys.stderr)
        return 1

    app = create_app()
    with app.app_context():
        try:
            universities, campuses = _validate_targets(manifest)
            plan = _check_account_ownership(manifest)
            if not args.apply:
                print(
                    "只读预检通过："
                    f"{len(universities)} 所学校，{plan['student_accounts']} 名学生，"
                    f"{plan['login_accounts']} 个登录账号。未写入数据库。"
                )
                return 0
            if args.confirm != CONFIRMATION:
                print(f"写入确认词必须为 {CONFIRMATION}。", file=sys.stderr)
                return 1
            counts = _apply(manifest, universities, campuses)
        except AppError as err:
            db.session.rollback()
            print(err.message, file=sys.stderr)
            return 1
        except Exception:
            db.session.rollback()
            raise
        print("三校合成测试数据已重建：" + json.dumps(counts, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

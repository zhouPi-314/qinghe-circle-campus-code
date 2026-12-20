"""三校合成测试账号清单的内容边界。"""

from __future__ import annotations

import csv

from app.core.auth import is_valid_phone
from tools import prepare_school_demo_manifest as demo


def test_manifest_targets_the_three_course_schools():
    manifest = demo.build_manifest()
    assert {school["university_code"] for school in manifest["schools"]} == {
        "4151010614",
        "4151010616",
        "4151014039",
    }
    students = [
        account
        for school in manifest["schools"]
        for account in school["accounts"]
        if account["kind"] == "student"
    ]
    assert len(students) == 12
    assert all(account["nickname"].endswith("测试生") for account in students)
    assert all(not is_valid_phone(account["phone"]) for account in students)


def test_manifest_resolves_major_codes_within_each_school(tmp_path, monkeypatch):
    """专业代码只要求校内唯一，相同代码不能跨校串用。"""
    seed = tmp_path / "same-major-code.csv"
    rows = [
        ("A001", "A-CS", "甲校计算机学院", "CS-01", "甲校软件工程"),
        ("B001", "B-CS", "乙校计算机学院", "CS-01", "乙校计算机科学"),
        ("C001", "C-CS", "丙校计算机学院", "CS-01", "丙校软件工程"),
    ]
    with seed.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            ["university_code", "college_code", "college_name", "major_code", "major_name"]
        )
        writer.writerows(rows)

    monkeypatch.setattr(
        demo,
        "SCHOOLS",
        tuple(
            {
                "university_code": code,
                "slug": code.lower(),
                "campus_code": "MAIN",
                "label": label,
                "students": (("测试生", "CS-01"),),
            }
            for code, label in (("A001", "甲校"), ("B001", "乙校"), ("C001", "丙校"))
        ),
    )
    manifest = demo.build_manifest(seed)
    majors = [
        next(
            account["major"]
            for account in school["accounts"]
            if account["kind"] == "student"
        )
        for school in manifest["schools"]
    ]
    assert majors == ["甲校软件工程", "乙校计算机科学", "丙校软件工程"]

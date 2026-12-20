"""生成三校合成测试账号清单（含随机一次性密码）。

输出文件含明文测试密码，必须写到受保护的本地目录并加入忽略规则。
本工具只生成清单，不连接或修改数据库。
"""

from __future__ import annotations

import argparse
import json
import secrets
import string
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DIRECTORY_SEED = PROJECT_ROOT / "data" / "academic_directory_demo_v1.csv"

SCHOOLS = (
    {
        "university_code": "4151010616",
        "slug": "cdut",
        "campus_code": "CHENGDU",
        "label": "成理",
        "students": (
            ("计科", "CDUT-CS-01"),
            ("软工", "CDUT-CS-02"),
            ("商管", "CDUT-BIZ-01"),
        ),
    },
    {
        "university_code": "4151010614",
        "slug": "uestc",
        "campus_code": "QINGSHUIHE",
        "label": "成电",
        "students": (
            ("通信", "UESTC-ICE-01"),
            ("计科", "UESTC-CS-01"),
            ("经管", "UESTC-SEM-01"),
        ),
    },
    {
        "university_code": "4151014039",
        "slug": "jj",
        "campus_code": "MAIN",
        "label": "锦江",
        "students": (
            ("计科甲", "JJ-CS-01"),
            ("软工乙", "JJ-CS-02"),
            ("会计丙", "JJ-BIZ-01"),
            ("数经丁", "JJ-DIG-01"),
            ("中文戊", "JJ-MEDIA-01"),
            ("计科己", "JJ-CS-01"),
        ),
    },
)


def _password() -> str:
    alphabet = string.ascii_letters + string.digits
    core = "".join(secrets.choice(alphabet) for _ in range(16))
    return f"Qh7!{core}"


def _read_majors(
    university_code: str, directory_seed: Path
) -> dict[str, tuple[str, str]]:
    import csv

    with directory_seed.open(encoding="utf-8-sig", newline="") as handle:
        return {
            row["major_code"]: (row["college_name"], row["major_name"])
            for row in csv.DictReader(handle)
            if row["university_code"] == university_code
        }


def build_manifest(directory_seed: Path = DIRECTORY_SEED) -> dict:
    sequence = 1

    def phone() -> str:
        # 故意不使用可触达的真实手机号段；测试账号通过学号 + 密码登录。
        nonlocal sequence
        value = f"1000000{sequence:04d}"
        sequence += 1
        return value

    schools = []
    for school in SCHOOLS:
        slug = school["slug"]
        majors = _read_majors(school["university_code"], directory_seed)
        accounts = [
            {
                "kind": "university_admin",
                "login_name": f"demo_{slug}_university_admin",
                "nickname": f"{school['label']}校级测试管理员",
                "password": _password(),
            },
            {
                "kind": "station_manager",
                "login_name": f"demo_{slug}_station_manager",
                "nickname": f"{school['label']}站点测试管理员",
                "password": _password(),
            },
        ]
        for index, (alias, major_code) in enumerate(school["students"], start=1):
            college_name, major_name = majors[major_code]
            accounts.append(
                {
                    "kind": "student",
                    "student_no": f"QHDEMO2617{slug.upper()}{index:02d}",
                    "login_name": None,
                    "nickname": f"{school['label']}{alias}测试生",
                    "phone": phone(),
                    "campus_code": school["campus_code"],
                    "grade": "2026级",
                    "class_name": f"课程测试{index:02d}班",
                    "college": college_name,
                    "major": major_name,
                    "password": _password(),
                }
            )
        schools.append(
            {
                "university_code": school["university_code"],
                "station_name": f"[课程演示]{school['label']}综合服务站",
                "accounts": accounts,
            }
        )
    return {
        "version": 1,
        "managed_prefix": "demo_",
        "legacy_demo_university_code": "QHDEMO2026",
        "platform_admin": {
            "login_name": "demo_platform_admin",
            "nickname": "课程演示平台管理员",
            "password": _password(),
        },
        "schools": schools,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="生成三校合成测试账号清单")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    output = args.output.resolve()
    if output.exists():
        print("输出文件已存在；为避免覆盖现有密码，请先确认后手动移走。", file=sys.stderr)
        return 1
    output.parent.mkdir(parents=True, exist_ok=True)
    payload = build_manifest()
    output.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    student_count = sum(
        1
        for school in payload["schools"]
        for account in school["accounts"]
        if account["kind"] == "student"
    )
    print(
        f"已生成 {len(payload['schools'])} 所学校、{student_count} 名学生账号，"
        f"以及校级/站点/平台测试账号。文件：{output}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

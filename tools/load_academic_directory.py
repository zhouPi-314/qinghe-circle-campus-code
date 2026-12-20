"""同步学院与专业目录种子。

用法：
    .venv/Scripts/python tools/load_academic_directory.py \
        --platform-login platform_admin \
        --file data/academic_directory_demo_v1.csv \
        --version demo-v1
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from sqlalchemy import select

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from app import create_app, db  # noqa: E402
from app.core.errors import AppError  # noqa: E402
from app.models.user import User  # noqa: E402
from app.services import directory_service  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="同步青禾流转学院与专业目录")
    parser.add_argument("--platform-login", required=True)
    parser.add_argument("--file", required=True, type=Path)
    parser.add_argument("--version", default="demo-v1")
    args = parser.parse_args()

    app = create_app()
    with app.app_context():
        actor = db.session.scalar(
            select(User).where(
                User.login_name == args.platform_login,
                User.role == "platform_admin",
                User.status == "active",
            )
        )
        if actor is None:
            print("未找到启用中的平台管理员。", file=sys.stderr)
            return 1
        try:
            result = directory_service.sync_directory(
                actor,
                csv_bytes=args.file.read_bytes(),
                catalog_version=args.version,
            )
        except (AppError, OSError) as err:
            print(getattr(err, "message", str(err)), file=sys.stderr)
            return 1
        print(
            f"目录同步完成：{result['rows']} 行，"
            f"{result['colleges']} 个学院，{result['majors']} 个专业。"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

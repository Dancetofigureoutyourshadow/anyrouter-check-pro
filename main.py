#!/usr/bin/env python3
"""
AnyRouter Check-Pro 桌面可视化自动签到工具
入口文件 — pywebview + HTML 架构
"""

from core.database import Database
from gui.app import create_app


def main() -> None:
    """启动应用"""
    db = Database()
    db.init_db()
    create_app(db)


if __name__ == '__main__':
    main()

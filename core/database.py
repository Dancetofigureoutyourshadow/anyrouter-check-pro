#!/usr/bin/env python3
"""
SQLite 数据库模块
负责账号配置、签到日志、余额记录的持久化存储
"""

import sqlite3
from pathlib import Path
from typing import Any

# 数据库文件路径（与 main.py 同目录）
DB_PATH = Path(__file__).resolve().parent.parent / 'data.db'


class Database:
    """SQLite 数据库封装

    单例使用，应用启动时初始化，自动建表。
    """

    def __init__(self, db_path: str | Path | None = None) -> None:
        self.db_path = str(db_path or DB_PATH)
        self.conn: sqlite3.Connection | None = None

    def _connect(self) -> sqlite3.Connection:
        """获取数据库连接（懒加载）"""
        if self.conn is None:
            self.conn = sqlite3.connect(self.db_path, check_same_thread=False)
            self.conn.row_factory = sqlite3.Row  # 支持字典式访问
            self.conn.execute('PRAGMA journal_mode=WAL')  # 提升并发性能
            self.conn.execute('PRAGMA foreign_keys=ON')
        return self.conn

    def close(self) -> None:
        """关闭数据库连接"""
        if self.conn:
            self.conn.close()
            self.conn = None

    # ─────────────────── 建表 ───────────────────

    def init_db(self) -> None:
        """初始化数据库，创建所有表（如不存在）"""
        conn = self._connect()
        conn.executescript('''
            CREATE TABLE IF NOT EXISTS accounts (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                name        TEXT NOT NULL DEFAULT '账号',
                provider    TEXT NOT NULL DEFAULT 'anyrouter',
                cookies     TEXT NOT NULL,
                api_user    TEXT NOT NULL,
                enabled     INTEGER NOT NULL DEFAULT 1,
                created_at  TEXT NOT NULL DEFAULT (datetime('now','localtime')),
                updated_at  TEXT NOT NULL DEFAULT (datetime('now','localtime'))
            );

            CREATE TABLE IF NOT EXISTS checkin_logs (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                account_id   INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
                account_name TEXT NOT NULL,
                status       TEXT NOT NULL,
                message      TEXT,
                before_quota REAL,
                after_quota  REAL,
                before_used  REAL,
                after_used   REAL,
                created_at   TEXT NOT NULL DEFAULT (datetime('now','localtime'))
            );

            CREATE TABLE IF NOT EXISTS balance_records (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                account_id   INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
                account_name TEXT NOT NULL,
                quota        REAL NOT NULL,
                used_quota   REAL NOT NULL,
                created_at   TEXT NOT NULL DEFAULT (datetime('now','localtime'))
            );
        ''')
        conn.commit()

    # ─────────────────── 账号 CRUD ───────────────────

    def add_account(self, name: str, provider: str, cookies: str, api_user: str) -> int:
        """新增账号，返回新账号 ID"""
        conn = self._connect()
        cursor = conn.execute(
            'INSERT INTO accounts (name, provider, cookies, api_user) VALUES (?, ?, ?, ?)',
            (name, provider, cookies, api_user),
        )
        conn.commit()
        return cursor.lastrowid  # type: ignore[return-value]

    def update_account(self, account_id: int, name: str, provider: str, cookies: str, api_user: str) -> None:
        """更新账号信息"""
        conn = self._connect()
        conn.execute(
            'UPDATE accounts SET name=?, provider=?, cookies=?, api_user=?, updated_at=datetime("now","localtime") WHERE id=?',
            (name, provider, cookies, api_user, account_id),
        )
        conn.commit()

    def delete_account(self, account_id: int) -> None:
        """删除账号（级联删除关联的签到日志和余额记录）"""
        conn = self._connect()
        conn.execute('DELETE FROM accounts WHERE id=?', (account_id,))
        conn.commit()

    def toggle_account(self, account_id: int) -> None:
        """切换账号启用/禁用状态"""
        conn = self._connect()
        conn.execute(
            'UPDATE accounts SET enabled = 1 - enabled, updated_at=datetime("now","localtime") WHERE id=?',
            (account_id,),
        )
        conn.commit()

    def get_accounts(self) -> list[dict[str, Any]]:
        """获取所有账号列表"""
        conn = self._connect()
        rows = conn.execute('SELECT * FROM accounts ORDER BY id').fetchall()
        return [dict(r) for r in rows]

    def get_enabled_accounts(self) -> list[dict[str, Any]]:
        """获取所有已启用的账号"""
        conn = self._connect()
        rows = conn.execute('SELECT * FROM accounts WHERE enabled=1 ORDER BY id').fetchall()
        return [dict(r) for r in rows]

    # ─────────────────── 签到日志 ───────────────────

    def add_checkin_log(
        self,
        account_id: int,
        account_name: str,
        status: str,
        message: str = '',
        before_quota: float | None = None,
        after_quota: float | None = None,
        before_used: float | None = None,
        after_used: float | None = None,
    ) -> None:
        """写入一条签到日志"""
        conn = self._connect()
        conn.execute(
            '''INSERT INTO checkin_logs
               (account_id, account_name, status, message, before_quota, after_quota, before_used, after_used)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)''',
            (account_id, account_name, status, message, before_quota, after_quota, before_used, after_used),
        )
        conn.commit()

    def get_checkin_logs(
        self,
        account_id: int | None = None,
        page: int = 1,
        page_size: int = 10,
    ) -> list[dict[str, Any]]:
        """分页查询签到历史日志

        Args:
            account_id: 筛选指定账号，None 表示全部
            page: 页码（从 1 开始）
            page_size: 每页条数
        """
        conn = self._connect()
        offset = (page - 1) * page_size
        if account_id is not None:
            rows = conn.execute(
                'SELECT * FROM checkin_logs WHERE account_id=? ORDER BY id DESC LIMIT ? OFFSET ?',
                (account_id, page_size, offset),
            ).fetchall()
        else:
            rows = conn.execute(
                'SELECT * FROM checkin_logs ORDER BY id DESC LIMIT ? OFFSET ?',
                (page_size, offset),
            ).fetchall()
        return [dict(r) for r in rows]

    def count_checkin_logs(self, account_id: int | None = None) -> int:
        """统计签到日志总数"""
        conn = self._connect()
        if account_id is not None:
            row = conn.execute(
                'SELECT COUNT(*) FROM checkin_logs WHERE account_id=?',
                (account_id,),
            ).fetchone()
        else:
            row = conn.execute('SELECT COUNT(*) FROM checkin_logs').fetchone()
        return row[0] if row else 0

    # ─────────────────── 余额记录 ───────────────────

    def add_balance_record(self, account_id: int, account_name: str, quota: float, used_quota: float) -> None:
        """写入一条余额快照"""
        conn = self._connect()
        conn.execute(
            'INSERT INTO balance_records (account_id, account_name, quota, used_quota) VALUES (?, ?, ?, ?)',
            (account_id, account_name, quota, used_quota),
        )
        conn.commit()

    def get_balance_records(self, account_id: int | None = None, limit: int = 100) -> list[dict[str, Any]]:
        """查询余额记录

        Args:
            account_id: 筛选指定账号，None 表示全部
            limit: 返回条数上限
        """
        conn = self._connect()
        if account_id is not None:
            rows = conn.execute(
                'SELECT * FROM balance_records WHERE account_id=? ORDER BY id DESC LIMIT ?',
                (account_id, limit),
            ).fetchall()
        else:
            rows = conn.execute('SELECT * FROM balance_records ORDER BY id DESC LIMIT ?', (limit,)).fetchall()
        return [dict(r) for r in rows]

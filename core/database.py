#!/usr/bin/env python3
"""
SQLite 数据库模块
负责账号配置、签到日志、余额记录的持久化存储
"""

import os
import sqlite3
from pathlib import Path
from typing import Any

# 数据库文件路径：%APPDATA%/anyrouter-check-pro/data.db
DB_PATH = Path(os.environ.get('APPDATA', Path.home())) / 'anyrouter-check-pro' / 'data.db'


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
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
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

            CREATE TABLE IF NOT EXISTS schedules (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                name         TEXT NOT NULL DEFAULT '定时任务',
                cron         TEXT NOT NULL,
                account_ids  TEXT NOT NULL DEFAULT '',
                enabled      INTEGER NOT NULL DEFAULT 1,
                last_run_at  TEXT,
                last_status  TEXT,
                last_message TEXT,
                created_at   TEXT NOT NULL DEFAULT (datetime('now','localtime')),
                updated_at   TEXT NOT NULL DEFAULT (datetime('now','localtime'))
            );

            CREATE TABLE IF NOT EXISTS schedule_logs (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                schedule_id     INTEGER NOT NULL REFERENCES schedules(id) ON DELETE CASCADE,
                schedule_name   TEXT NOT NULL,
                status          TEXT NOT NULL,
                account_total   INTEGER NOT NULL DEFAULT 0,
                account_success INTEGER NOT NULL DEFAULT 0,
                message         TEXT,
                created_at      TEXT NOT NULL DEFAULT (datetime('now','localtime'))
            );

            CREATE TABLE IF NOT EXISTS providers (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                name            TEXT NOT NULL UNIQUE,
                domain          TEXT NOT NULL,
                login_path      TEXT NOT NULL DEFAULT '/login',
                sign_in_path    TEXT,
                user_info_path  TEXT NOT NULL DEFAULT '/api/user/self',
                api_user_key    TEXT NOT NULL DEFAULT 'new-api-user',
                bypass_method   TEXT,
                waf_cookie_names TEXT NOT NULL DEFAULT '[]',
                is_builtin      INTEGER NOT NULL DEFAULT 0,
                created_at      TEXT NOT NULL DEFAULT (datetime('now','localtime')),
                updated_at      TEXT NOT NULL DEFAULT (datetime('now','localtime'))
            );
        ''')
        # 老 schedules 表迁移：补 account_ids 列
        cols = {row[1] for row in conn.execute('PRAGMA table_info(schedules)').fetchall()}
        if 'account_ids' not in cols:
            conn.execute("ALTER TABLE schedules ADD COLUMN account_ids TEXT NOT NULL DEFAULT ''")
        conn.commit()

        # 内置 Provider 模板（is_builtin=1）
        _builtin_providers = [
            ('anyrouter', 'https://anyrouter.top', '/login', '/api/user/sign_in',
             '/api/user/self', 'new-api-user', 'waf_cookies',
             '["acw_tc","cdn_sec_tc","acw_sc__v2"]'),
            ('agentrouter', 'https://agentrouter.org', '/login', None,
             '/api/user/self', 'new-api-user', 'waf_cookies',
             '["acw_tc"]'),
        ]
        for row in _builtin_providers:
            conn.execute(
                '''INSERT OR IGNORE INTO providers
                   (name, domain, login_path, sign_in_path, user_info_path, api_user_key, bypass_method, waf_cookie_names, is_builtin)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1)''',
                row,
            )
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
        status: str | None = None,
        page: int = 1,
        page_size: int = 10,
    ) -> list[dict[str, Any]]:
        """分页查询签到历史日志

        Args:
            account_id: 筛选指定账号，None 表示全部
            status: 筛选状态（success/failed/already_checked），None 表示全部
            page: 页码（从 1 开始）
            page_size: 每页条数
        """
        conn = self._connect()
        offset = (page - 1) * page_size

        conditions: list[str] = []
        params: list[Any] = []
        if account_id is not None:
            conditions.append('account_id=?')
            params.append(account_id)
        if status:
            conditions.append('status=?')
            params.append(status)

        where = f'WHERE {" AND ".join(conditions)}' if conditions else ''
        sql = f'SELECT * FROM checkin_logs {where} ORDER BY id DESC LIMIT ? OFFSET ?'
        params.extend([page_size, offset])
        rows = conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]

    def count_checkin_logs(self, account_id: int | None = None, status: str | None = None) -> int:
        """统计签到日志总数"""
        conn = self._connect()
        conditions: list[str] = []
        params: list[Any] = []
        if account_id is not None:
            conditions.append('account_id=?')
            params.append(account_id)
        if status:
            conditions.append('status=?')
            params.append(status)
        where = f'WHERE {" AND ".join(conditions)}' if conditions else ''
        sql = f'SELECT COUNT(*) FROM checkin_logs {where}'
        row = conn.execute(sql, params).fetchone()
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

    def get_balance_records(
        self,
        account_id: int | None = None,
        page: int = 1,
        page_size: int = 20,
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        """查询余额记录（分页）

        Args:
            account_id: 筛选指定账号，None 表示全部
            page: 页码（从 1 开始）
            page_size: 每页条数
            limit: 直接指定返回条数上限（兼容旧调用，优先于分页）
        """
        conn = self._connect()
        conditions: list[str] = []
        params: list[Any] = []
        if account_id is not None:
            conditions.append('account_id=?')
            params.append(account_id)
        where = f'WHERE {" AND ".join(conditions)}' if conditions else ''

        if limit is not None:
            sql = f'SELECT * FROM balance_records {where} ORDER BY id DESC LIMIT ?'
            params.append(limit)
        else:
            offset = (page - 1) * page_size
            sql = f'SELECT * FROM balance_records {where} ORDER BY id DESC LIMIT ? OFFSET ?'
            params.extend([page_size, offset])

        rows = conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]

    def count_balance_records(self, account_id: int | None = None) -> int:
        """统计余额记录总数"""
        conn = self._connect()
        conditions: list[str] = []
        params: list[Any] = []
        if account_id is not None:
            conditions.append('account_id=?')
            params.append(account_id)
        where = f'WHERE {" AND ".join(conditions)}' if conditions else ''
        row = conn.execute(f'SELECT COUNT(*) FROM balance_records {where}', params).fetchone()
        return row[0] if row else 0

    # ─────────────────── 定时任务 ───────────────────

    def add_schedule(self, name: str, cron: str, account_ids: str = '') -> int:
        """新增定时任务，返回新任务 ID

        Args:
            account_ids: JSON 字符串如 '[1,3,5]'，空字符串表示"所有启用账号"
        """
        conn = self._connect()
        cursor = conn.execute(
            'INSERT INTO schedules (name, cron, account_ids) VALUES (?, ?, ?)',
            (name, cron, account_ids),
        )
        conn.commit()
        return cursor.lastrowid  # type: ignore[return-value]

    def update_schedule(self, schedule_id: int, name: str, cron: str, account_ids: str = '') -> None:
        """更新定时任务"""
        conn = self._connect()
        conn.execute(
            'UPDATE schedules SET name=?, cron=?, account_ids=?, updated_at=datetime("now","localtime") WHERE id=?',
            (name, cron, account_ids, schedule_id),
        )
        conn.commit()

    def delete_schedule(self, schedule_id: int) -> None:
        """删除定时任务"""
        conn = self._connect()
        conn.execute('DELETE FROM schedules WHERE id=?', (schedule_id,))
        conn.commit()

    def toggle_schedule(self, schedule_id: int) -> None:
        """切换启用/禁用"""
        conn = self._connect()
        conn.execute(
            'UPDATE schedules SET enabled = 1 - enabled, updated_at=datetime("now","localtime") WHERE id=?',
            (schedule_id,),
        )
        conn.commit()

    def get_schedules(self) -> list[dict[str, Any]]:
        """获取所有定时任务"""
        conn = self._connect()
        rows = conn.execute('SELECT * FROM schedules ORDER BY id').fetchall()
        return [dict(r) for r in rows]

    def get_enabled_schedules(self) -> list[dict[str, Any]]:
        """获取所有启用的定时任务"""
        conn = self._connect()
        rows = conn.execute('SELECT * FROM schedules WHERE enabled=1 ORDER BY id').fetchall()
        return [dict(r) for r in rows]

    def update_schedule_run(self, schedule_id: int, status: str, message: str) -> None:
        """回写定时任务的上次执行结果"""
        conn = self._connect()
        conn.execute(
            'UPDATE schedules SET last_run_at=datetime("now","localtime"), last_status=?, last_message=? WHERE id=?',
            (status, message, schedule_id),
        )
        conn.commit()

    # ─────────────────── 定时任务执行日志 ───────────────────

    def add_schedule_log(
        self,
        schedule_id: int,
        schedule_name: str,
        status: str,
        account_total: int,
        account_success: int,
        message: str = '',
    ) -> None:
        """写入一条定时任务执行日志"""
        conn = self._connect()
        conn.execute(
            '''INSERT INTO schedule_logs
               (schedule_id, schedule_name, status, account_total, account_success, message)
               VALUES (?, ?, ?, ?, ?, ?)''',
            (schedule_id, schedule_name, status, account_total, account_success, message),
        )
        conn.commit()

    def get_schedule_logs(
        self,
        schedule_id: int | None = None,
        page: int = 1,
        page_size: int = 10,
    ) -> list[dict[str, Any]]:
        """分页查询定时任务执行日志"""
        conn = self._connect()
        offset = (page - 1) * page_size
        if schedule_id is not None:
            rows = conn.execute(
                'SELECT * FROM schedule_logs WHERE schedule_id=? ORDER BY id DESC LIMIT ? OFFSET ?',
                (schedule_id, page_size, offset),
            ).fetchall()
        else:
            rows = conn.execute(
                'SELECT * FROM schedule_logs ORDER BY id DESC LIMIT ? OFFSET ?',
                (page_size, offset),
            ).fetchall()
        return [dict(r) for r in rows]

    def count_schedule_logs(self, schedule_id: int | None = None) -> int:
        """统计定时任务执行日志总数"""
        conn = self._connect()
        if schedule_id is not None:
            row = conn.execute(
                'SELECT COUNT(*) FROM schedule_logs WHERE schedule_id=?',
                (schedule_id,),
            ).fetchone()
        else:
            row = conn.execute('SELECT COUNT(*) FROM schedule_logs').fetchone()
        return row[0] if row else 0

    # ─────────────────── 按时间删除日志 ───────────────────

    def delete_checkin_logs_before(self, before: str) -> int:
        """删除指定时间之前的签到日志，返回删除行数"""
        conn = self._connect()
        cursor = conn.execute('DELETE FROM checkin_logs WHERE created_at < ?', (before,))
        conn.commit()
        return cursor.rowcount

    def delete_balance_records_before(self, before: str) -> int:
        """删除指定时间之前的余额记录，返回删除行数"""
        conn = self._connect()
        cursor = conn.execute('DELETE FROM balance_records WHERE created_at < ?', (before,))
        conn.commit()
        return cursor.rowcount

    def delete_schedule_logs_before(self, before: str) -> int:
        """删除指定时间之前的定时任务执行日志，返回删除行数"""
        conn = self._connect()
        cursor = conn.execute('DELETE FROM schedule_logs WHERE created_at < ?', (before,))
        conn.commit()
        return cursor.rowcount

    def delete_all_checkin_logs(self) -> int:
        """清空全部签到日志，返回删除行数"""
        conn = self._connect()
        cursor = conn.execute('DELETE FROM checkin_logs')
        conn.commit()
        return cursor.rowcount

    def delete_all_balance_records(self) -> int:
        """清空全部余额记录，返回删除行数"""
        conn = self._connect()
        cursor = conn.execute('DELETE FROM balance_records')
        conn.commit()
        return cursor.rowcount

    def delete_all_schedule_logs(self) -> int:
        """清空全部定时任务执行日志，返回删除行数"""
        conn = self._connect()
        cursor = conn.execute('DELETE FROM schedule_logs')
        conn.commit()
        return cursor.rowcount

    # ─────────────────── Provider 站点配置 ───────────────────

    def get_providers(self) -> list[dict[str, Any]]:
        """获取全部 Provider 配置"""
        conn = self._connect()
        rows = conn.execute('SELECT * FROM providers ORDER BY is_builtin DESC, id').fetchall()
        return [dict(r) for r in rows]

    def add_provider(
        self, name: str, domain: str, login_path: str = '/login',
        sign_in_path: str | None = '/api/user/sign_in',
        user_info_path: str = '/api/user/self', api_user_key: str = 'new-api-user',
        bypass_method: str | None = None, waf_cookie_names: list[str] | None = None,
    ) -> int:
        """新增 Provider，返回新 ID"""
        import json as _json
        conn = self._connect()
        cursor = conn.execute(
            '''INSERT INTO providers
               (name, domain, login_path, sign_in_path, user_info_path, api_user_key, bypass_method, waf_cookie_names)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)''',
            (name, domain, login_path, sign_in_path, user_info_path, api_user_key,
             bypass_method, _json.dumps(waf_cookie_names or [])),
        )
        conn.commit()
        return cursor.lastrowid  # type: ignore[return-value]

    def update_provider(
        self, provider_id: int, name: str, domain: str, login_path: str = '/login',
        sign_in_path: str | None = '/api/user/sign_in',
        user_info_path: str = '/api/user/self', api_user_key: str = 'new-api-user',
        bypass_method: str | None = None, waf_cookie_names: list[str] | None = None,
    ) -> None:
        """更新 Provider"""
        import json as _json
        conn = self._connect()
        conn.execute(
            '''UPDATE providers SET name=?, domain=?, login_path=?, sign_in_path=?,
               user_info_path=?, api_user_key=?, bypass_method=?, waf_cookie_names=?,
               updated_at=datetime("now","localtime") WHERE id=?''',
            (name, domain, login_path, sign_in_path, user_info_path, api_user_key,
             bypass_method, _json.dumps(waf_cookie_names or []), provider_id),
        )
        conn.commit()

    def delete_provider(self, provider_id: int) -> None:
        """删除 Provider"""
        conn = self._connect()
        conn.execute('DELETE FROM providers WHERE id=?', (provider_id,))
        conn.commit()

    def count_accounts_by_provider(self, provider_name: str) -> int:
        """统计使用某 Provider 的账号数量"""
        conn = self._connect()
        row = conn.execute('SELECT COUNT(*) FROM accounts WHERE provider=?', (provider_name,)).fetchone()
        return row[0] if row else 0

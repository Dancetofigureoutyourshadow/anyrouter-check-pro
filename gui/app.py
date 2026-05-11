#!/usr/bin/env python3
"""
pywebview 应用模块
创建桌面窗口，暴露 Python API 给 HTML 前端调用
"""

import json
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

import webview

from core.checkin import detect_browser, run_checkin_batch
from core.database import Database

HTML_DIR = Path(__file__).resolve().parent / 'html'


class Api:
    """暴露给 JS 前端的 Python API

    所有公开方法均可通过 window.pywebview.api.xxx() 调用。
    返回值会自动序列化为 JSON 传回 JS。
    """

    def __init__(self, db: Database) -> None:
        self.db = db
        self._window: webview.Window | None = None

    def set_window(self, window: webview.Window) -> None:
        """绑定 pywebview 窗口实例（用于 JS 交互）"""
        self._window = window

    # ─────────── 环境检测 ───────────

    def check_playwright(self) -> str:
        """检测浏览器环境：优先用系统 Edge，否则检测 Playwright Chromium"""
        edge_info = detect_browser()
        if edge_info['found']:
            return json.dumps({'installed': True, 'edge': edge_info})
        result: dict[str, Any] = {'installed': False, 'edge': edge_info}
        try:
            from playwright.sync_api import sync_playwright
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                browser.close()
            result['installed'] = True
        except Exception:
            pass
        return json.dumps(result)

    def install_playwright(self) -> str:
        """下载安装 Playwright Chromium 浏览器（后台执行，通过日志回调）"""
        thread = threading.Thread(target=self._do_install_playwright, daemon=True)
        thread.start()
        return json.dumps({'success': True})

    def _do_install_playwright(self) -> None:
        """后台线程：执行 playwright install chromium"""
        self._js_env_log('[环境] 开始下载 Chromium 浏览器，请稍候...')
        try:
            process = subprocess.Popen(
                [sys.executable, '-m', 'playwright', 'install', 'chromium'],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                encoding='utf-8',
                errors='replace',
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0,
            )
            for line in process.stdout:
                text = line.rstrip()
                if text:
                    self._js_env_log(text)
            process.wait()
            if process.returncode == 0:
                self._js_env_log('[环境] Chromium 下载完成！')
                self._js_env_done(True)
            else:
                self._js_env_log(f'[环境] 下载失败，退出码: {process.returncode}')
                self._js_env_done(False)
        except Exception as e:
            self._js_env_log(f'[环境] 下载异常: {e}')
            self._js_env_done(False)

    def _js_env_log(self, message: str) -> None:
        """向 JS 推送环境检测日志"""
        if self._window:
            safe = json.dumps(message, ensure_ascii=False)
            self._window.evaluate_js(f"window.appendEnvLog({safe})")

    def _js_env_done(self, success: bool) -> None:
        """通知 JS 环境安装完成"""
        if self._window:
            self._window.evaluate_js(f"window.onEnvInstallDone({str(success).lower()})")

    # ─────────── 账号管理 ───────────

    def get_accounts(self) -> str:
        """获取全部账号列表"""
        return json.dumps(self.db.get_accounts(), ensure_ascii=False)

    def add_account(self, name: str, provider: str, cookies: str, api_user: str) -> str:
        """新增账号"""
        account_id = self.db.add_account(name, provider, cookies, api_user)
        return json.dumps({'success': True, 'id': account_id})

    def update_account(self, account_id: int, name: str, provider: str, cookies: str, api_user: str) -> str:
        """更新账号"""
        self.db.update_account(account_id, name, provider, cookies, api_user)
        return json.dumps({'success': True})

    def delete_account(self, account_id: int) -> str:
        """删除账号"""
        self.db.delete_account(account_id)
        return json.dumps({'success': True})

    def toggle_account(self, account_id: int) -> str:
        """切换账号启用/禁用"""
        self.db.toggle_account(account_id)
        return json.dumps({'success': True})

    # ─────────── 签到执行 ───────────

    def get_enabled_accounts(self) -> str:
        """获取已启用的账号列表"""
        return json.dumps(self.db.get_enabled_accounts(), ensure_ascii=False)

    def start_checkin(self, account_ids: str) -> str:
        """启动签到（后台线程执行，通过 evaluate_js 回传日志）"""
        ids = json.loads(account_ids)
        all_accounts = self.db.get_enabled_accounts()

        if not ids:
            accounts = all_accounts
        else:
            accounts = [a for a in all_accounts if a['id'] in ids]

        if not accounts:
            self._js_log('[系统] 没有可签到的账号')
            self._js_checkin_done('[]')
            return json.dumps({'success': True})

        # 后台线程执行签到
        thread = threading.Thread(target=self._run_checkin, args=(accounts,), daemon=True)
        thread.start()
        return json.dumps({'success': True})

    def _run_checkin(self, accounts: list[dict]) -> None:
        """签到线程：执行签到并回传结果"""
        import asyncio

        def log_cb(msg: str) -> None:
            self._js_log(msg)

        loop = asyncio.new_event_loop()
        try:
            results = loop.run_until_complete(
                run_checkin_batch(accounts, headless=True, log_callback=log_cb)
            )
        except Exception as e:
            self._js_log(f'[系统] 签到异常: {e}')
            results = []
        finally:
            loop.close()

        # 保存结果到数据库
        for result in results:
            account_id = result.get('account_id')
            if not account_id:
                continue

            success = result.get('success', False)
            account_name = self._find_account_name(account_id)

            self.db.add_checkin_log(
                account_id=account_id,
                account_name=account_name,
                status='success' if success else 'failed',
                message=result.get('message', ''),
                before_quota=result.get('before_quota'),
                after_quota=result.get('after_quota'),
                before_used=result.get('before_used'),
                after_used=result.get('after_used'),
            )

            after_quota = result.get('after_quota')
            after_used = result.get('after_used')
            if after_quota is not None and after_used is not None:
                self.db.add_balance_record(
                    account_id=account_id,
                    account_name=account_name,
                    quota=after_quota,
                    used_quota=after_used,
                )

        self._js_checkin_done(json.dumps(results, ensure_ascii=False))

    def _find_account_name(self, account_id: int) -> str:
        """根据 ID 查找账号名称"""
        for acc in self.db.get_accounts():
            if acc['id'] == account_id:
                return acc['name']
        return f'账号#{account_id}'

    def _js_log(self, message: str) -> None:
        """向 JS 推送一行日志"""
        if self._window:
            safe = json.dumps(message, ensure_ascii=False)
            self._window.evaluate_js(f"window.appendLog({safe})")

    def _js_checkin_done(self, results_json: str) -> None:
        """通知 JS 签到完成"""
        if self._window:
            safe = results_json.replace('\\', '\\\\').replace("'", "\\'")
            self._window.evaluate_js(f"window.onCheckinDone('{safe}')")

    # ─────────── 签到历史 ───────────

    def get_checkin_logs(self, account_id: str = 'null', page: str = '1', page_size: str = '10') -> str:
        """获取签到日志（分页）"""
        aid = None if account_id == 'null' else int(account_id)
        p = max(int(page), 1)
        ps = min(max(int(page_size), 1), 100)
        data = self.db.get_checkin_logs(account_id=aid, page=p, page_size=ps)
        total = self.db.count_checkin_logs(account_id=aid)
        return json.dumps({
            'data': data,
            'total': total,
            'page': p,
            'page_size': ps,
        }, ensure_ascii=False)

    # ─────────── 余额数据 ───────────

    def get_balance_records(self, account_id: str = 'null') -> str:
        """获取余额记录"""
        aid = None if account_id == 'null' else int(account_id)
        return json.dumps(self.db.get_balance_records(account_id=aid), ensure_ascii=False)

    def get_latest_balances(self) -> str:
        """获取每个账号最新余额快照"""
        accounts = self.db.get_accounts()
        result = []
        for acc in accounts:
            records = self.db.get_balance_records(account_id=acc['id'], limit=1)
            if records:
                rec = records[0]
                result.append({
                    'name': acc['name'],
                    'provider': acc['provider'],
                    'quota': rec['quota'],
                    'used_quota': rec['used_quota'],
                })
            else:
                result.append({
                    'name': acc['name'],
                    'provider': acc['provider'],
                    'quota': None,
                    'used_quota': None,
                })
        return json.dumps(result, ensure_ascii=False)


def create_app(db: Database) -> None:
    """创建并启动 pywebview 桌面窗口"""
    api = Api(db)

    window = webview.create_window(
        title='AnyRouter Check-Pro',
        url=str(HTML_DIR / 'index.html'),
        js_api=api,
        width=1100,
        height=720,
        min_size=(960, 640),
        text_select=True,
    )
    api.set_window(window)

    webview.start(debug=False)

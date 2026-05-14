#!/usr/bin/env python3
"""
pywebview 应用模块
创建桌面窗口，暴露 Python API 给 HTML 前端调用
"""

import json
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

import webview

from core import cron as cron_module
from core.checkin import detect_browser, run_checkin_batch
from core.config import load_providers
from core.database import Database
from core.scheduler import TimingWheelScheduler

if hasattr(sys, '_MEIPASS'):
    HTML_DIR = Path(sys._MEIPASS) / 'gui' / 'html'
else:
    HTML_DIR = Path(__file__).resolve().parent / 'html'


class Api:
    """暴露给 JS 前端的 Python API

    所有公开方法均可通过 window.pywebview.api.xxx() 调用。
    返回值会自动序列化为 JSON 传回 JS。
    """

    def __init__(self, db: Database) -> None:
        self.db = db
        self._window: webview.Window | None = None
        self._is_maximized = False
        # 全局签到锁：手动签到与定时签到串行，避免并发开两个 Chromium
        self._checkin_lock = threading.Lock()
        self._scheduler = TimingWheelScheduler(callback=self._on_schedule_fire)

    def set_window(self, window: webview.Window) -> None:
        """绑定 pywebview 窗口实例（用于 JS 交互）"""
        self._window = window

    def start_scheduler(self) -> None:
        """启动定时任务调度器，装载所有已启用任务"""
        for s in self.db.get_enabled_schedules():
            try:
                self._scheduler.add(s['id'], s['cron'])
            except Exception:
                # 非法 cron 表达式跳过，不阻塞应用启动
                pass
        self._scheduler.start()

    def shutdown(self) -> None:
        """窗口关闭时调用，停止调度器"""
        self._scheduler.stop()

    # ─────────── 窗口控制 ───────────

    def minimize(self) -> None:
        """最小化窗口"""
        if self._window:
            self._window.minimize()

    def toggle_maximize(self) -> str:
        """最大化/还原切换，返回当前是否最大化"""
        if self._window:
            if self._is_maximized:
                self._window.restore()
                self._is_maximized = False
            else:
                self._window.maximize()
                self._is_maximized = True
            return json.dumps({'maximized': self._is_maximized})
        return json.dumps({'maximized': False})

    def close(self) -> None:
        """关闭窗口"""
        if self._window:
            self._window.destroy()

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

    # ─────────── 站点配置管理 ───────────

    def get_provider_names(self) -> str:
        """获取所有 Provider 名称列表（供前端下拉选择）"""
        return json.dumps(list(load_providers(self.db).keys()), ensure_ascii=False)

    def get_providers(self) -> str:
        """获取全部 Provider 配置"""
        return json.dumps(self.db.get_providers(), ensure_ascii=False)

    def add_provider(
        self, name: str, domain: str, login_path: str = '/login',
        sign_in_path: str = '/api/user/sign_in',
        user_info_path: str = '/api/user/self', api_user_key: str = 'new-api-user',
        bypass_method: str = '', waf_cookie_names: str = '[]',
    ) -> str:
        """新增 Provider 站点"""
        try:
            cookies = json.loads(waf_cookie_names) if waf_cookie_names else []
        except json.JSONDecodeError:
            cookies = []
        sp = sign_in_path if sign_in_path else None
        bm = bypass_method if bypass_method else None
        try:
            pid = self.db.add_provider(
                name=name, domain=domain, login_path=login_path,
                sign_in_path=sp, user_info_path=user_info_path,
                api_user_key=api_user_key, bypass_method=bm,
                waf_cookie_names=cookies,
            )
            return json.dumps({'success': True, 'id': pid})
        except Exception as e:
            return json.dumps({'success': False, 'error': str(e)}, ensure_ascii=False)

    def update_provider(
        self, provider_id: int, name: str, domain: str, login_path: str = '/login',
        sign_in_path: str = '/api/user/sign_in',
        user_info_path: str = '/api/user/self', api_user_key: str = 'new-api-user',
        bypass_method: str = '', waf_cookie_names: str = '[]',
    ) -> str:
        """更新 Provider 站点"""
        try:
            cookies = json.loads(waf_cookie_names) if waf_cookie_names else []
        except json.JSONDecodeError:
            cookies = []
        sp = sign_in_path if sign_in_path else None
        bm = bypass_method if bypass_method else None
        try:
            self.db.update_provider(
                provider_id=provider_id, name=name, domain=domain,
                login_path=login_path, sign_in_path=sp,
                user_info_path=user_info_path, api_user_key=api_user_key,
                bypass_method=bm, waf_cookie_names=cookies,
            )
            return json.dumps({'success': True})
        except Exception as e:
            return json.dumps({'success': False, 'error': str(e)}, ensure_ascii=False)

    def delete_provider(self, provider_id: int, provider_name: str) -> str:
        """删除 Provider 站点（若有关联账号则拒绝）"""
        count = self.db.count_accounts_by_provider(provider_name)
        if count > 0:
            return json.dumps({
                'success': False,
                'error': f'该站点下有 {count} 个账号，请先删除或迁移相关账号',
            }, ensure_ascii=False)
        self.db.delete_provider(provider_id)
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
        """手动签到的后台线程：调用统一签到方法，并把结果回推 JS"""
        def log_cb(msg: str) -> None:
            self._js_log(msg)

        results = self._execute_checkin(accounts, log_cb)
        self._js_checkin_done(json.dumps(results, ensure_ascii=False))

    def _execute_checkin(
        self,
        accounts: list[dict],
        log_callback: Any,
    ) -> list[dict[str, Any]]:
        """统一签到入口（手动 + 定时共用）

        - 全局锁串行执行，防止并发开两个 Chromium
        - 跑完后写 checkin_logs 与 balance_records
        """
        import asyncio

        with self._checkin_lock:
            loop = asyncio.new_event_loop()
            try:
                results = loop.run_until_complete(
                    run_checkin_batch(accounts, headless=True, log_callback=log_callback, db=self.db)
                )
            except Exception as e:
                if log_callback:
                    log_callback(f'[系统] 签到异常: {e}')
                results = []
            finally:
                loop.close()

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

            return results

    def _on_schedule_fire(self, schedule_id: int) -> None:
        """定时任务到点回调（在调度器线程内执行）"""
        schedules = self.db.get_schedules()
        schedule = next((s for s in schedules if s['id'] == schedule_id), None)
        name = schedule['name'] if schedule else f'#{schedule_id}'

        enabled_accounts = self.db.get_enabled_accounts()

        # 按 account_ids 过滤；空字符串 = 所有启用账号（向后兼容）
        target_ids: set[int] = set()
        if schedule and schedule.get('account_ids'):
            try:
                target_ids = set(json.loads(schedule['account_ids']))
            except Exception:
                target_ids = set()

        if target_ids:
            accounts = [a for a in enabled_accounts if a['id'] in target_ids]
        else:
            accounts = enabled_accounts

        if not accounts:
            self.db.update_schedule_run(schedule_id, 'failed', '无可签到账号')
            self.db.add_schedule_log(schedule_id, name, 'failed', 0, 0, '无可签到账号')
            self._js_log(f'[定时:{name}] 无可签到账号')
            return

        # 收集本次执行的全部账号级日志，写入 schedule_logs.message 供详情查看
        collected: list[str] = []

        def log_cb(msg: str) -> None:
            self._js_log(f'[定时:{name}] {msg}')
            collected.append(msg)

        log_cb(f'触发签到（{len(accounts)} 个账号）')
        results = self._execute_checkin(accounts, log_cb)
        total = len(results)
        success = sum(1 for r in results if r.get('success'))

        if total == 0:
            status, summary = 'failed', '执行失败'
        elif success == total:
            status, summary = 'success', f'成功 {success}/{total}'
        elif success == 0:
            status, summary = 'failed', f'成功 {success}/{total}'
        else:
            status, summary = 'partial', f'成功 {success}/{total}'

        log_cb(f'完成：{summary}')

        # schedules 表只存简短结果（任务列表显示），schedule_logs 存完整日志
        self.db.update_schedule_run(schedule_id, status, summary)
        full_log = '\n'.join(collected)
        self.db.add_schedule_log(schedule_id, name, status, total, success, full_log)

        # 通知前端弹出完成提示
        self._js_schedule_done(name, status, summary)

    def _js_schedule_done(self, name: str, status: str, summary: str) -> None:
        """向 JS 推送定时任务完成通知"""
        if self._window:
            payload = json.dumps({'name': name, 'status': status, 'summary': summary}, ensure_ascii=False)
            self._window.evaluate_js(f"window.onScheduleDone({payload})")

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

    def get_checkin_logs(
        self,
        account_id: str = 'null',
        status: str = 'null',
        page: str = '1',
        page_size: str = '10',
    ) -> str:
        """获取签到日志（分页 + 状态筛选）"""
        aid = None if account_id == 'null' else int(account_id)
        st = None if status == 'null' else status
        p = max(int(page), 1)
        ps = min(max(int(page_size), 1), 100)
        data = self.db.get_checkin_logs(account_id=aid, status=st, page=p, page_size=ps)
        total = self.db.count_checkin_logs(account_id=aid, status=st)
        return json.dumps({
            'data': data,
            'total': total,
            'page': p,
            'page_size': ps,
        }, ensure_ascii=False)

    # ─────────── 余额数据 ───────────

    def get_balance_records(
        self,
        account_id: str = 'null',
        page: str = '1',
        page_size: str = '20',
    ) -> str:
        """获取余额记录（分页）"""
        aid = None if account_id == 'null' else int(account_id)
        p = max(int(page), 1)
        ps = min(max(int(page_size), 1), 100)
        data = self.db.get_balance_records(account_id=aid, page=p, page_size=ps)
        total = self.db.count_balance_records(account_id=aid)
        return json.dumps({
            'data': data,
            'total': total,
            'page': p,
            'page_size': ps,
        }, ensure_ascii=False)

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

    # ─────────── 定时任务 ───────────

    def get_schedules(self) -> str:
        """获取全部定时任务"""
        return json.dumps(self.db.get_schedules(), ensure_ascii=False)

    def add_schedule(self, name: str, cron_expr: str, account_ids: str = '') -> str:
        """新增定时任务（同时注册到时间轮）

        Args:
            account_ids: JSON 字符串如 '[1,3,5]'，空字符串表示"所有启用账号"
        """
        cron_expr = (cron_expr or '').strip()
        name = (name or '').strip() or '定时任务'
        try:
            cron_module.parse(cron_expr)
        except Exception as e:
            return json.dumps({'success': False, 'error': f'Cron 表达式非法: {e}'}, ensure_ascii=False)

        sid = self.db.add_schedule(name, cron_expr, account_ids or '')
        try:
            self._scheduler.add(sid, cron_expr)
        except Exception as e:
            return json.dumps({'success': False, 'error': str(e)}, ensure_ascii=False)
        return json.dumps({'success': True, 'id': sid}, ensure_ascii=False)

    def update_schedule(self, schedule_id: int, name: str, cron_expr: str, account_ids: str = '') -> str:
        """更新定时任务"""
        cron_expr = (cron_expr or '').strip()
        name = (name or '').strip() or '定时任务'
        try:
            cron_module.parse(cron_expr)
        except Exception as e:
            return json.dumps({'success': False, 'error': f'Cron 表达式非法: {e}'}, ensure_ascii=False)

        self.db.update_schedule(schedule_id, name, cron_expr, account_ids or '')
        # 仅在启用状态下才注册到时间轮
        row = next((s for s in self.db.get_schedules() if s['id'] == schedule_id), None)
        try:
            if row and row['enabled']:
                self._scheduler.update(schedule_id, cron_expr)
            else:
                self._scheduler.remove(schedule_id)
        except Exception as e:
            return json.dumps({'success': False, 'error': str(e)}, ensure_ascii=False)
        return json.dumps({'success': True}, ensure_ascii=False)

    def delete_schedule(self, schedule_id: int) -> str:
        """删除定时任务"""
        self.db.delete_schedule(schedule_id)
        self._scheduler.remove(schedule_id)
        return json.dumps({'success': True}, ensure_ascii=False)

    def toggle_schedule(self, schedule_id: int) -> str:
        """切换启用/禁用，同步时间轮"""
        self.db.toggle_schedule(schedule_id)
        row = next((s for s in self.db.get_schedules() if s['id'] == schedule_id), None)
        if row:
            try:
                if row['enabled']:
                    self._scheduler.add(schedule_id, row['cron'])
                else:
                    self._scheduler.remove(schedule_id)
            except Exception as e:
                return json.dumps({'success': False, 'error': str(e)}, ensure_ascii=False)
        return json.dumps({'success': True}, ensure_ascii=False)

    def run_schedule_now(self, schedule_id: int) -> str:
        """立即执行一次定时任务（后台线程）"""
        thread = threading.Thread(target=self._on_schedule_fire, args=(schedule_id,), daemon=True)
        thread.start()
        return json.dumps({'success': True}, ensure_ascii=False)

    def preview_cron(self, cron_expr: str) -> str:
        """预览 cron 未来 5 次触发时间，供前端展示"""
        cron_expr = (cron_expr or '').strip()
        try:
            times = cron_module.preview(cron_expr, datetime.now(), count=5)
        except Exception as e:
            return json.dumps({'success': False, 'error': str(e)}, ensure_ascii=False)
        return json.dumps({
            'success': True,
            'next_runs': [t.strftime('%Y-%m-%d %H:%M:%S') for t in times],
        }, ensure_ascii=False)

    def get_schedule_logs(
        self,
        schedule_id: str = 'null',
        page: str = '1',
        page_size: str = '10',
    ) -> str:
        """获取定时任务执行历史日志（分页）"""
        sid = None if schedule_id == 'null' else int(schedule_id)
        p = max(int(page), 1)
        ps = min(max(int(page_size), 1), 100)
        data = self.db.get_schedule_logs(schedule_id=sid, page=p, page_size=ps)
        total = self.db.count_schedule_logs(schedule_id=sid)
        return json.dumps({
            'data': data,
            'total': total,
            'page': p,
            'page_size': ps,
        }, ensure_ascii=False)

    # ─────────── 按时间删除日志 ───────────

    def delete_checkin_logs(self, before: str = '', mode: str = 'before') -> str:
        """删除签到日志

        Args:
            before: 时间字符串（mode=before 时使用），格式 'YYYY-MM-DD HH:MM:SS'
            mode: 'before' 删除指定时间之前，'all' 清空全部
        """
        if mode == 'all':
            count = self.db.delete_all_checkin_logs()
        else:
            count = self.db.delete_checkin_logs_before(before)
        return json.dumps({'success': True, 'deleted': count}, ensure_ascii=False)

    def delete_balance_logs(self, before: str = '', mode: str = 'before') -> str:
        """删除余额记录

        Args:
            before: 时间字符串（mode=before 时使用），格式 'YYYY-MM-DD HH:MM:SS'
            mode: 'before' 删除指定时间之前，'all' 清空全部
        """
        if mode == 'all':
            count = self.db.delete_all_balance_records()
        else:
            count = self.db.delete_balance_records_before(before)
        return json.dumps({'success': True, 'deleted': count}, ensure_ascii=False)

    def delete_schedule_logs(self, before: str = '', mode: str = 'before') -> str:
        """删除定时任务执行日志

        Args:
            before: 时间字符串（mode=before 时使用），格式 'YYYY-MM-DD HH:MM:SS'
            mode: 'before' 删除指定时间之前，'all' 清空全部
        """
        if mode == 'all':
            count = self.db.delete_all_schedule_logs()
        else:
            count = self.db.delete_schedule_logs_before(before)
        return json.dumps({'success': True, 'deleted': count}, ensure_ascii=False)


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
        frameless=True,
    )
    api.set_window(window)
    window.events.closed += api.shutdown
    api.start_scheduler()

    webview.start(debug=False)

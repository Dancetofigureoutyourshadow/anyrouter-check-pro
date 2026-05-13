#!/usr/bin/env python3
"""
签到核心逻辑模块
所有 HTTP 请求通过 Playwright BrowserContext 发起，
依赖浏览器上下文自动处理阿里云 WAF 的 JS challenge 与 cookies 同步
"""

import json
import subprocess
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from playwright.async_api import Page, async_playwright

from core.config import ProviderConfig, load_providers

_USER_AGENT = (
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
    'AppleWebKit/537.36 (KHTML, like Gecko) '
    'Chrome/138.0.0.0 Safari/537.36'
)

# 模块级缓存：启动时检测的浏览器路径，None 表示未检测到
_browser_executable: str | None = None

_REGISTRY_KEYS = [
    ('Edge', r'HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe'),
    ('Chrome', r'HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe'),
]


def _query_registry(reg_path: str) -> str | None:
    """从注册表查询可执行文件路径"""
    try:
        result = subprocess.run(
            ['reg', 'query', reg_path, '/ve'],
            capture_output=True, text=True, timeout=5,
        )
        if result.returncode != 0:
            return None
        for line in result.stdout.splitlines():
            line = line.strip()
            if 'REG_SZ' in line:
                # 格式: (默认)    REG_SZ    C:\...\xxx.exe
                path = line.split('REG_SZ', 1)[1].strip()
                if Path(path).exists():
                    return path
        return None
    except Exception:
        return None


def detect_browser() -> dict[str, Any]:
    """检测系统浏览器（优先 Edge，其次 Chrome）

    Returns:
        {'found': bool, 'path': str | None, 'browser': str | None}
    """
    global _browser_executable
    for name, reg_key in _REGISTRY_KEYS:
        path = _query_registry(reg_key)
        if path:
            _browser_executable = path
            return {'found': True, 'path': path, 'browser': name}
    _browser_executable = None
    return {'found': False, 'path': None, 'browser': None}


# ─────────────────── Cookies 解析 ───────────────────

def parse_cookies(cookies_data: dict | str) -> dict[str, str]:
    """解析 cookies 数据

    支持 dict 和 "key1=val1; key2=val2" 字符串两种格式。
    """
    if isinstance(cookies_data, dict):
        return cookies_data

    if isinstance(cookies_data, str):
        cookies_dict: dict[str, str] = {}
        for cookie in cookies_data.split(';'):
            if '=' in cookie:
                key, value = cookie.strip().split('=', 1)
                cookies_dict[key] = value
        return cookies_dict
    return {}


# ─────────────────── 浏览器内 HTTP 请求 ───────────────────

async def _fetch_user_info(
    page: Page,
    url: str,
    headers: dict[str, str],
) -> dict[str, Any]:
    """通过浏览器页面内 fetch() 查询用户信息（余额）

    在 Chromium 网络栈里发起请求，TLS 指纹与真浏览器一致，
    阿里云 WAF 会识别为合法浏览器，跳过 JS challenge。
    """
    js = """
    async ({url, headers}) => {
        try {
            const r = await fetch(url, { method: 'GET', headers, credentials: 'include' });
            return { status: r.status, text: await r.text() };
        } catch (e) {
            return { status: 0, text: 'fetch error: ' + String(e) };
        }
    }
    """
    try:
        result = await page.evaluate(js, {'url': url, 'headers': headers})
        status = result.get('status', 0)
        text = result.get('text', '')

        if status != 200:
            return {'success': False, 'error': f'HTTP {status}'}

        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            return {'success': False, 'error': f'非 JSON 响应: {text[:80]}'}

        if not data.get('success'):
            return {'success': False, 'error': data.get('message', 'success=False')}

        user_data = data.get('data', {})
        quota = round(user_data.get('quota', 0) / 500000, 2)
        used_quota = round(user_data.get('used_quota', 0) / 500000, 2)
        return {'success': True, 'quota': quota, 'used_quota': used_quota}
    except Exception as e:
        return {'success': False, 'error': f'evaluate 异常: {str(e)[:80]}'}


async def _do_sign_in(
    page: Page,
    sign_in_url: str,
    headers: dict[str, str],
) -> tuple[bool, str]:
    """通过浏览器页面内 fetch() 执行签到 POST 请求"""
    sign_in_headers = {
        **headers,
        'Content-Type': 'application/json',
        'X-Requested-With': 'XMLHttpRequest',
    }
    js = """
    async ({url, headers}) => {
        try {
            const r = await fetch(url, { method: 'POST', headers, credentials: 'include' });
            return { status: r.status, text: await r.text() };
        } catch (e) {
            return { status: 0, text: 'fetch error: ' + String(e) };
        }
    }
    """
    try:
        result = await page.evaluate(js, {'url': sign_in_url, 'headers': sign_in_headers})
        status = result.get('status', 0)
        text = result.get('text', '')

        if status != 200:
            return False, f'HTTP {status}'

        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            if 'success' in text.lower():
                return True, '签到成功'
            return False, f'非 JSON 响应: {text[:80]}'

        if data.get('ret') == 1 or data.get('code') == 0 or data.get('success'):
            return True, '签到成功'

        error_msg = data.get('msg', data.get('message', '未知错误'))
        already_keywords = ['已经签到', '已签到', '重复签到', 'already checked', 'already signed']
        if any(kw in error_msg.lower() for kw in already_keywords):
            return True, '今日已签到'

        return False, error_msg
    except Exception as e:
        return False, f'evaluate 异常: {str(e)[:80]}'


# ─────────────────── 单账号签到流程 ───────────────────

async def check_in_account(
    account: dict[str, Any],
    provider_config: ProviderConfig,
    headless: bool = True,
    log_callback: Any = None,
) -> dict[str, Any]:
    """为单个账号执行完整签到流程

    全程复用同一个 Playwright BrowserContext，让浏览器自动处理
    阿里云 WAF 的 JS challenge 与 cookies 演化。

    流程：注入业务 cookies → 访问登录页（预热 WAF）→
          查余额 → 签到 → 查余额
    """
    account_name = account['name']

    def log(msg: str) -> None:
        if log_callback:
            log_callback(f'[{account_name}] {msg}')

    log('开始处理...')

    user_cookies = parse_cookies(account['cookies'])
    if not user_cookies:
        log('Cookies 解析失败')
        return {'success': False, 'message': 'Cookies 格式无效'}

    hostname = urlparse(provider_config.domain).hostname
    if not hostname:
        log(f'Provider domain 非法: {provider_config.domain}')
        return {'success': False, 'message': 'Provider domain 非法'}

    try:
        async with async_playwright() as p:
            launch_opts: dict[str, Any] = {
                'headless': headless,
                'args': [
                    '--disable-blink-features=AutomationControlled',
                    '--disable-dev-shm-usage',
                    '--no-sandbox',
                    '--ignore-certificate-errors',
                    '--ssl-version-min=tls1',
                    '--ssl-version-max=tls13',
                    '--cipher-suite-blacklist=',
                    '--allow-running-insecure-content',
                ],
            }
            if _browser_executable:
                launch_opts['executable_path'] = _browser_executable
            else:
                launch_opts['channel'] = 'msedge'

            browser = await p.chromium.launch(**launch_opts)
            try:
                context = await browser.new_context(
                    user_agent=_USER_AGENT,
                    viewport={'width': 1920, 'height': 1080},
                    ignore_https_errors=True,
                )

                # 注入用户业务 cookies（Playwright 会同时供 page 与 context.request 使用）
                await context.add_cookies([
                    {'name': k, 'value': v, 'domain': hostname, 'path': '/'}
                    for k, v in user_cookies.items()
                ])

                # 访问登录页，让阿里云 WAF 的 JS challenge 在浏览器内执行完毕
                page = await context.new_page()
                login_url = f'{provider_config.domain}{provider_config.login_path}'
                log(f'访问登录页: {login_url}')
                try:
                    await page.goto(login_url, wait_until='networkidle')
                    try:
                        await page.wait_for_function(
                            'document.readyState === "complete"', timeout=5000,
                        )
                    except Exception:
                        await page.wait_for_timeout(3000)
                except Exception as e:
                    log(f'访问登录页失败: {e}')
                    return {'success': False, 'message': f'WAF 预热失败: {str(e)[:80]}'}

                log('WAF 预热完成')

                headers = {
                    'Accept': 'application/json, text/plain, */*',
                    'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.8',
                    'Referer': provider_config.domain,
                    'Origin': provider_config.domain,
                    provider_config.api_user_key: account['api_user'],
                }

                user_info_url = f'{provider_config.domain}{provider_config.user_info_path}'

                # 签到前余额
                before = await _fetch_user_info(page, user_info_url, headers)
                before_quota = before.get('quota') if before.get('success') else None
                before_used = before.get('used_quota') if before.get('success') else None
                if before.get('success'):
                    log(f'签到前余额: ${before_quota}，已消耗: ${before_used}')
                else:
                    log(f'查询签到前余额失败: {before.get("error")}')

                # 执行签到
                if provider_config.needs_manual_check_in():
                    sign_in_url = f'{provider_config.domain}{provider_config.sign_in_path}'
                    success, message = await _do_sign_in(page, sign_in_url, headers)
                    log(f'签到结果: {message}')
                else:
                    success, message = True, '自动签到（查询触发）'
                    log(message)

                # 签到后余额
                after = await _fetch_user_info(page, user_info_url, headers)
                after_quota = after.get('quota') if after.get('success') else None
                after_used = after.get('used_quota') if after.get('success') else None
                if after.get('success'):
                    log(f'签到后余额: ${after_quota}，已消耗: ${after_used}')
                else:
                    log(f'查询签到后余额失败: {after.get("error")}')

                log('\n')

                return {
                    'success': success,
                    'message': message,
                    'before_quota': before_quota,
                    'after_quota': after_quota,
                    'before_used': before_used,
                    'after_used': after_used,
                }
            finally:
                await browser.close()

    except Exception as e:
        log(f'签到异常: {e}')
        return {'success': False, 'message': f'异常: {str(e)[:80]}'}


# ─────────────────── 批量签到 ───────────────────

async def run_checkin_batch(
    accounts: list[dict[str, Any]],
    headless: bool = True,
    log_callback: Any = None,
    db: Any = None,
) -> list[dict[str, Any]]:
    """批量执行签到（串行）"""
    providers = load_providers(db)
    results: list[dict[str, Any]] = []

    for account in accounts:
        provider_name = account['provider']
        provider_config = providers.get(provider_name)

        if not provider_config:
            msg = f'Provider "{provider_name}" 不存在'
            if log_callback:
                log_callback(f'[{account["name"]}] {msg}')
            results.append({'account_id': account['id'], 'success': False, 'message': msg})
            continue

        result = await check_in_account(account, provider_config, headless=headless, log_callback=log_callback)
        result['account_id'] = account['id']
        results.append(result)

    return results

#!/usr/bin/env python3
"""
签到核心逻辑模块
使用 Playwright 获取 WAF cookies，httpx 执行签到 API
"""

import json
import subprocess
from pathlib import Path
from typing import Any

import httpx
from playwright.async_api import async_playwright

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


# ─────────────────── WAF Cookies 获取 ───────────────────

async def get_waf_cookies(
    account_name: str,
    login_url: str,
    required_cookies: list[str],
    log_callback: Any = None,
) -> dict[str, str] | None:
    """使用 Playwright 获取 WAF cookies

    启动 headless Chromium 访问登录页，等待 WAF JS challenge 执行完成后提取 cookies。

    Args:
        account_name:     账号名称（日志用）
        login_url:        登录页 URL
        required_cookies: 需要的 cookie 名称列表
        log_callback:     日志回调

    Returns:
        成功返回 {cookie_name: value}，失败返回 None
    """

    def log(msg: str) -> None:
        if log_callback:
            log_callback(f'[{account_name}] {msg}')

    log('正在启动浏览器获取 WAF Cookies...')

    try:
        async with async_playwright() as p:
            launch_opts: dict[str, Any] = {
                'headless': True,
                'args': [
                    '--disable-blink-features=AutomationControlled',
                    '--disable-dev-shm-usage',
                    '--no-sandbox',
                    '--ignore-certificate-errors',
                ],
            }
            if _browser_executable:
                launch_opts['executable_path'] = _browser_executable
            else:
                launch_opts['channel'] = 'msedge'
            browser = await p.chromium.launch(**launch_opts)
            context = await browser.new_context(
                user_agent=_USER_AGENT,
                viewport={'width': 1920, 'height': 1080},
            )
            page = await context.new_page()

            try:
                log(f'访问登录页: {login_url}')
                await page.goto(login_url, wait_until='networkidle')

                # 等待 JS challenge 执行完成
                try:
                    await page.wait_for_function('document.readyState === "complete"', timeout=5000)
                except Exception:
                    await page.wait_for_timeout(3000)

                cookies = await context.cookies()

                waf_cookies: dict[str, str] = {}
                for cookie in cookies:
                    name = cookie.get('name')
                    value = cookie.get('value')
                    if name in required_cookies and value:
                        waf_cookies[name] = value

                missing = [c for c in required_cookies if c not in waf_cookies]
                if missing:
                    log(f'缺少目标 cookies: {missing}')
                    all_names = [c['name'] for c in cookies]
                    log(f'当前所有 cookies: {all_names}')
                    await browser.close()
                    return None

                log(f'WAF Cookies 获取成功: {list(waf_cookies.keys())}')
                await browser.close()
                return waf_cookies

            except Exception as e:
                log(f'获取 WAF cookies 异常: {e}')
                await browser.close()
                return None

    except Exception as e:
        log(f'浏览器启动异常: {e}')
        return None


# ─────────────────── 用户信息 & 签到 ───────────────────

def get_user_info(
    client: httpx.Client,
    headers: dict[str, str],
    user_info_url: str,
) -> dict[str, Any]:
    """获取用户信息（余额等）

    Returns:
        {'success': True, 'quota': float, 'used_quota': float}
        或 {'success': False, 'error': str}
    """
    try:
        response = client.get(user_info_url, headers=headers, timeout=30)
        if response.status_code == 200:
            data = response.json()
            if data.get('success'):
                user_data = data.get('data', {})
                quota = round(user_data.get('quota', 0) / 500000, 2)
                used_quota = round(user_data.get('used_quota', 0) / 500000, 2)
                return {'success': True, 'quota': quota, 'used_quota': used_quota}
        return {'success': False, 'error': f'HTTP {response.status_code}'}
    except Exception as e:
        return {'success': False, 'error': str(e)[:80]}


def execute_check_in(
    client: httpx.Client,
    account_name: str,
    provider_config: ProviderConfig,
    headers: dict[str, str],
) -> tuple[bool, str]:
    """执行签到请求

    Returns:
        (success: bool, message: str)
    """
    checkin_headers = headers.copy()
    checkin_headers.update({
        'Content-Type': 'application/json',
        'X-Requested-With': 'XMLHttpRequest',
    })

    sign_in_url = f'{provider_config.domain}{provider_config.sign_in_path}'
    response = client.post(sign_in_url, headers=checkin_headers, timeout=30)

    if response.status_code != 200:
        return False, f'HTTP {response.status_code}'

    try:
        result = response.json()
        if result.get('ret') == 1 or result.get('code') == 0 or result.get('success'):
            return True, '签到成功'

        error_msg = result.get('msg', result.get('message', '未知错误'))
        already_keywords = ['已经签到', '已签到', '重复签到', 'already checked', 'already signed']
        if any(kw in error_msg.lower() for kw in already_keywords):
            return True, '今日已签到'

        return False, error_msg
    except json.JSONDecodeError:
        if 'success' in response.text.lower():
            return True, '签到成功'
        return False, '响应格式异常'


# ─────────────────── 单账号签到流程 ───────────────────

async def check_in_account(
    account: dict[str, Any],
    provider_config: ProviderConfig,
    headless: bool = True,
    log_callback: Any = None,
) -> dict[str, Any]:
    """为单个账号执行完整签到流程

    流程：准备 cookies → 获取签到前余额 → 执行签到 → 获取签到后余额
    """
    account_name = account['name']

    def log(msg: str) -> None:
        if log_callback:
            log_callback(f'[{account_name}] {msg}')

    log('开始处理...')

    # 解析用户 cookies
    user_cookies = parse_cookies(account['cookies'])
    if not user_cookies:
        log('Cookies 解析失败')
        return {'success': False, 'message': 'Cookies 格式无效'}

    # 获取 WAF cookies（如果需要）
    waf_cookies: dict[str, str] = {}
    if provider_config.needs_waf_cookies():
        login_url = f'{provider_config.domain}{provider_config.login_path}'
        waf_cookies = await get_waf_cookies(
            account_name, login_url, provider_config.waf_cookie_names,
            log_callback=log_callback,
        )
        if not waf_cookies:
            return {'success': False, 'message': 'WAF Cookies 获取失败'}

    # 合并所有 cookies
    all_cookies = {**waf_cookies, **user_cookies}

    # 构建请求
    client = httpx.Client(timeout=30.0)
    try:
        client.cookies.update(all_cookies)

        headers = {
            'User-Agent': _USER_AGENT,
            'Accept': 'application/json, text/plain, */*',
            'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.8',
            'Accept-Encoding': 'gzip, deflate, br, zstd',
            'Referer': provider_config.domain,
            'Origin': provider_config.domain,
            'Connection': 'keep-alive',
            'Sec-Fetch-Dest': 'empty',
            'Sec-Fetch-Mode': 'cors',
            'Sec-Fetch-Site': 'same-origin',
            provider_config.api_user_key: account['api_user'],
        }

        user_info_url = f'{provider_config.domain}{provider_config.user_info_path}'

        # 签到前余额
        before = get_user_info(client, headers, user_info_url)
        before_quota = before.get('quota') if before.get('success') else None
        before_used = before.get('used_quota') if before.get('success') else None
        if before.get('success'):
            log(f'签到前余额: ${before_quota}，已消耗: ${before_used}')

        # 执行签到
        if provider_config.needs_manual_check_in():
            success, message = execute_check_in(client, account_name, provider_config, headers)
            log(f'签到结果: {message}')
        else:
            success, message = True, '自动签到（查询触发）'
            log(message)

        # 签到后余额
        after = get_user_info(client, headers, user_info_url)
        after_quota = after.get('quota') if after.get('success') else None
        after_used = after.get('used_quota') if after.get('success') else None
        if after.get('success'):
            log(f'签到后余额: ${after_quota}，已消耗: ${after_used}')

        log('\n')

        return {
            'success': success,
            'message': message,
            'before_quota': before_quota,
            'after_quota': after_quota,
            'before_used': before_used,
            'after_used': after_used,
        }

    except Exception as e:
        log(f'签到异常: {e}')
        return {'success': False, 'message': f'异常: {str(e)[:80]}'}
    finally:
        client.close()


# ─────────────────── 批量签到 ───────────────────

async def run_checkin_batch(
    accounts: list[dict[str, Any]],
    headless: bool = True,
    log_callback: Any = None,
) -> list[dict[str, Any]]:
    """批量执行签到（串行）"""
    providers = load_providers()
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

#!/usr/bin/env python3
"""
Provider 配置模块
定义签到站点的域名、路径、WAF 绕过方式等配置
"""

import json
import os
from dataclasses import dataclass, field
from typing import Literal

from dotenv import load_dotenv

load_dotenv()


@dataclass
class ProviderConfig:
    """签到站点 Provider 配置

    Attributes:
        name:            Provider 名称标识（如 'anyrouter'）
        domain:          站点域名（如 'https://anyrouter.top'）
        login_path:      登录页路径，用于 Playwright 获取 WAF cookies
        sign_in_path:    签到接口路径，None 表示访问用户信息时自动签到
        user_info_path:  用户信息接口路径
        api_user_key:    请求头中标识用户的 key
        bypass_method:   WAF 绕过方式，'waf_cookies' 或 None
        waf_cookie_names:需要获取的 WAF cookie 名称列表
    """

    name: str
    domain: str
    login_path: str = '/login'
    sign_in_path: str | None = '/api/user/sign_in'
    user_info_path: str = '/api/user/self'
    api_user_key: str = 'new-api-user'
    bypass_method: Literal['waf_cookies'] | None = None
    waf_cookie_names: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        """校验 WAF cookie 名称，过滤空值"""
        required: set[str] = set()
        if self.waf_cookie_names:
            for item in self.waf_cookie_names:
                name = '' if not isinstance(item, str) else item.strip()
                if name:
                    required.add(name)
        if not required:
            self.bypass_method = None
        self.waf_cookie_names = list(required)

    @classmethod
    def from_dict(cls, name: str, data: dict) -> 'ProviderConfig':
        """从字典创建 ProviderConfig

        Args:
            name: Provider 名称
            data: 配置字典，必须包含 'domain' 键
        """
        return cls(
            name=name,
            domain=data['domain'],
            login_path=data.get('login_path', '/login'),
            sign_in_path=data.get('sign_in_path', '/api/user/sign_in'),
            user_info_path=data.get('user_info_path', '/api/user/self'),
            api_user_key=data.get('api_user_key', 'new-api-user'),
            bypass_method=data.get('bypass_method'),
            waf_cookie_names=data.get('waf_cookie_names', []),
        )

    def needs_waf_cookies(self) -> bool:
        """判断是否需要通过 Playwright 获取 WAF cookies"""
        return self.bypass_method == 'waf_cookies'

    def needs_manual_check_in(self) -> bool:
        """判断是否需要手动调用签到接口（sign_in_path 非空）"""
        return self.sign_in_path is not None


def load_providers() -> dict[str, ProviderConfig]:
    """加载所有 Provider 配置

    优先使用内置的 anyrouter / agentrouter，
    再从环境变量 PROVIDERS（JSON）加载自定义配置进行覆盖。
    """
    providers: dict[str, ProviderConfig] = {
        'anyrouter': ProviderConfig(
            name='anyrouter',
            domain='https://anyrouter.top',
            login_path='/login',
            sign_in_path='/api/user/sign_in',
            user_info_path='/api/user/self',
            api_user_key='new-api-user',
            bypass_method='waf_cookies',
            waf_cookie_names=['acw_tc', 'cdn_sec_tc', 'acw_sc__v2'],
        ),
        'agentrouter': ProviderConfig(
            name='agentrouter',
            domain='https://agentrouter.org',
            login_path='/login',
            sign_in_path=None,  # 自动签到，无需单独接口
            user_info_path='/api/user/self',
            api_user_key='new-api-user',
            bypass_method='waf_cookies',
            waf_cookie_names=['acw_tc'],
        ),
    }

    # 从环境变量加载自定义 Provider（可选）
    providers_str = os.getenv('PROVIDERS')
    if providers_str:
        try:
            data = json.loads(providers_str)
            if isinstance(data, dict):
                for name, cfg in data.items():
                    try:
                        providers[name] = ProviderConfig.from_dict(name, cfg)
                    except Exception as e:
                        print(f'[WARNING] 解析 Provider "{name}" 失败: {e}')
        except json.JSONDecodeError:
            print('[WARNING] 环境变量 PROVIDERS 不是合法 JSON，已忽略')

    return providers


def get_provider_choices() -> list[str]:
    """获取所有可用 Provider 名称列表（用于 GUI 下拉选择）"""
    return list(load_providers().keys())

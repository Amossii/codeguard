"""用户模型设置与 OpenCode 适配；持久化引用，凭据仅存在任务内存和容器 tmpfs。"""

import json
import os
import re
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ModelSettings(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    base_url: str = Field(min_length=1, max_length=2000)
    model_name: str = Field(min_length=1, max_length=200)
    env_key: str = Field(pattern=r'^[A-Za-z_][A-Za-z0-9_]*$', max_length=200)
    api_type: Literal['openai-compatible', 'openai-responses', 'anthropic'] = 'openai-compatible'

    # 输入服务根地址；输出规范 URL；拒绝内嵌凭据、查询参数及现有代理不支持的端口。
    @field_validator('base_url')
    @classmethod
    def validate_url(cls, value):
        url = urlsplit(value)
        if (url.scheme not in ('http', 'https') or not url.hostname or url.username is not None
                or url.password is not None or url.query or url.fragment or url.port not in (None, 80, 443)
                or any(char.isspace() or ord(char) < 32 for char in value) or '{' in value or '}' in value):
            raise ValueError('base_url 须为 HTTP/HTTPS 根地址，不含凭据、查询参数，仅支持 80/443 端口')
        return value.rstrip('/')

    # 输入模型名称；保持服务端名称（含斜杠），但禁止配置变量插值及控制字符。
    @field_validator('model_name')
    @classmethod
    def validate_model(cls, value):
        if any(ord(char) < 32 for char in value) or '{' in value or '}' in value:
            raise ValueError('model_name 不能包含控制字符或配置变量')
        return value

    # 输入后端环境；输出凭据，错误只包含变量名，绝不包含变量值。
    def credential(self):
        value = os.environ.get(self.env_key, '')
        if not value.strip():
            raise ValueError(f'后端环境变量 {self.env_key} 未设置或为空')
        return value


# 输入 JSONC 配置路径；输出 JSON 对象，保留字符串内的 URL 和注释字符。
def read_config(path):
    if not path.exists():
        return {}
    text = path.read_text()
    text = re.sub(r'"(?:\\.|[^"\\])*"|//[^\n]*|/\*[\s\S]*?\*/',
                  lambda match: match[0] if match[0].startswith('"') else '', text)
    text = re.sub(r'"(?:\\.|[^"\\])*"|,\s*(?=[}\]])', lambda match: match[0] if match[0].startswith('"') else '', text)
    return json.loads(text)


# 输入可选用户设置；输出任务私有快照（包含秘密），禁止持久化整个返回值。
def capture_runtime(settings=None):
    if settings is not None:
        selected = ModelSettings.model_validate(settings)
        packages = {'openai-compatible': '@ai-sdk/openai-compatible',
                    'openai-responses': '@ai-sdk/openai', 'anthropic': '@ai-sdk/anthropic'}
        provider = 'codeguard-custom'
        # 自定义 Provider 不继承宿主机同名配置；主模型和辅助模型固定到同一选择。
        model = f'{provider}/{selected.model_name}'
        config = {'model': model, 'small_model': model, 'enabled_providers': [provider],
                  'provider': {provider: {'npm': packages[selected.api_type], 'name': 'CodeGuard',
                      'options': {'baseURL': selected.base_url, 'apiKey': selected.credential()},
                      'models': {selected.model_name: {'name': selected.model_name}}}}}
        return {'config': config, 'env': {}, 'auth': None, 'settings': selected.model_dump()}
    user_config = read_config(Path(os.environ.get('OPENCODE_CONFIG', Path.home() / '.config/opencode/opencode.jsonc')))
    user_config.update(json.loads(os.environ.get('OPENCODE_CONFIG_CONTENT', '{}')))
    config = {key: value for key, value in user_config.items()
              if key in {'model', 'small_model', 'provider', 'enabled_providers', 'disabled_providers'}}
    names = ('OPENAI_API_KEY', 'ANTHROPIC_API_KEY', 'GOOGLE_GENERATIVE_AI_API_KEY', 'DEEPSEEK_API_KEY', 'AZURE_OPENAI_API_KEY')
    env = {key: os.environ[key] for key in names if key in os.environ}
    auth_file = Path.home() / '.local/share/opencode/auth.json'
    return {'config': config, 'env': env, 'auth': json.loads(auth_file.read_text()) if auth_file.exists() else None,
            'settings': None}
